"""Durable DocMind-to-PostgreSQL/Milvus Local RAG V2 ingestion."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from .ingestion import StructureAwareChunker, layout_to_block


class IngestionStatus:
    PENDING = "PENDING"
    DOCMIND_RUNNING = "DOCMIND_RUNNING"
    DOCMIND_DONE = "DOCMIND_DONE"
    INDEX_PENDING = "INDEX_PENDING"
    INDEXED = "INDEXED"
    FAILED = "FAILED"


def _models():
    try:
        from models.knowledge import (
            Document,
            DocumentIngestionOperation,
            KnowledgeChunk,
        )
    except ImportError:  # pragma: no cover - package import mode
        from app.models.knowledge import (
            Document,
            DocumentIngestionOperation,
            KnowledgeChunk,
        )
    return Document, DocumentIngestionOperation, KnowledgeChunk


def _dependencies():
    try:
        from service.docmind_service import DocMindService
        from service.embedding_service import generate_embedding
        from service.milvus_service import get_milvus_service
    except ImportError:  # pragma: no cover - package import mode
        from app.service.docmind_service import DocMindService
        from app.service.embedding_service import generate_embedding
        from app.service.milvus_service import get_milvus_service
    return DocMindService, generate_embedding, get_milvus_service


def _scope_ids(document_id: str, knowledge_base_id: str, user_id: str):
    return UUID(str(document_id)), UUID(str(knowledge_base_id)), UUID(str(user_id))


def _scope_query(db: Any, model: Any, *, document_id: UUID, knowledge_base_id: UUID, user_id: UUID):
    document_identity = (
        model.document_id if hasattr(model, "document_id") else model.id
    )
    return db.query(model).filter(
        document_identity == document_id,
        model.knowledge_base_id == knowledge_base_id,
        model.user_id == user_id,
    )


def _operation_result(
    operation: Any,
    *,
    success: bool = False,
    message: str = "",
    document_count: int = 0,
) -> Dict[str, Any]:
    return {
        "success": success,
        "message": message,
        "document_count": document_count,
        "operation_id": str(operation.operation_id) if operation is not None else None,
        "status": operation.status if operation is not None else None,
        "attempt_count": operation.attempt_count if operation is not None else 0,
        "external_task_id": operation.external_task_id if operation is not None else None,
        "source_file_releasable": bool(
            operation is not None and operation.external_task_id
        ),
    }


def collect_docmind_layouts(service: Any, task_id: str, layout_step_size: int = 10) -> List[Any]:
    """Collect raw layout blocks while retaining their page/layout metadata."""
    layouts: List[Any] = []
    layout_num = 0
    while True:
        result = service.get_result(task_id, layout_num, layout_step_size)
        if not result:
            break
        batch = getattr(result, "layouts", None)
        if batch is None and isinstance(result, dict):
            batch = result.get("layouts", [])
        batch = list(batch or [])
        if not batch:
            break
        layouts.extend(batch)
        layout_num += len(batch)
        if len(batch) < layout_step_size:
            break
    return layouts


def _get_or_create_operation(
    db: Any, *, document_id: UUID, knowledge_base_id: UUID, user_id: UUID
) -> Optional[Any]:
    Document, Operation, _ = _models()
    document = _scope_query(
        db,
        Document,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
    ).first()
    if document is None:
        return None

    operation = _scope_query(
        db,
        Operation,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
    ).first()
    if operation is not None:
        return operation

    operation = Operation(
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        status=IngestionStatus.PENDING,
        attempt_count=0,
        started_at=datetime.utcnow(),
    )
    db.add(operation)
    try:
        db.commit()
        return operation
    except IntegrityError:
        # A concurrent caller may have created the one allowed logical operation.
        db.rollback()
        return _scope_query(
            db,
            Operation,
            document_id=document_id,
            knowledge_base_id=knowledge_base_id,
            user_id=user_id,
        ).first()


def _locked_operation(
    db: Any, *, document_id: UUID, knowledge_base_id: UUID, user_id: UUID
) -> Optional[Any]:
    _, Operation, _ = _models()
    return _scope_query(
        db,
        Operation,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
    ).with_for_update().first()


def _docmind_outcome(
    service: Any,
    task_id: str,
    *,
    poll_interval: float,
    max_wait: float,
) -> tuple[str, str]:
    """Return success, failed, or running without treating a timeout as failure."""
    started = time.monotonic()
    while True:
        status_data = service.query_status(task_id)
        if not status_data:
            return "running", "DocMind 状态暂时不可用，可继续恢复"
        raw_status = status_data.get("Status", status_data.get("status", ""))
        status = str(raw_status or "").lower()
        if status == "success":
            return "success", ""
        if status in {"failed", "failure", "error"}:
            return "failed", f"DocMind 外部任务失败: {raw_status}"
        if time.monotonic() - started >= max_wait:
            return "running", "DocMind 任务仍在运行，可继续恢复"
        time.sleep(poll_interval)


def _canonical_chunk_values(row: Any) -> Dict[str, Any]:
    return {
        "chunk_id": row.id,
        "document_id": str(row.document_id),
        "knowledge_base_id": str(row.knowledge_base_id),
        "user_id": str(row.user_id),
        "filename": row.filename,
        "file_type": row.file_type or "",
        "chunk_index": row.chunk_index,
        "page_start": row.page_start,
        "page_end": row.page_end,
        "heading": row.heading or "",
        "section_path": row.section_path or [],
        "original_content": row.original_content,
        "retrieval_content": row.retrieval_content,
        "content_hash": row.content_hash,
        "previous_chunk_id": row.previous_chunk_id or "",
        "next_chunk_id": row.next_chunk_id or "",
        "parent_section_id": row.parent_section_id or "",
        "block_id": row.block_id or "",
    }


def rebuild_document_index(
    *,
    user_id: str,
    knowledge_base_id: str,
    document_id: str,
    db: Any,
    embedder: Optional[Callable[[List[str]], Any]] = None,
    milvus: Any = None,
) -> int:
    """Rebuild one tenant-scoped Milvus document from canonical PostgreSQL chunks."""
    Document, _, KnowledgeChunk = _models()
    document_uuid, kb_uuid, user_uuid = _scope_ids(
        document_id, knowledge_base_id, user_id
    )
    owned_document = _scope_query(
        db,
        Document,
        document_id=document_uuid,
        knowledge_base_id=kb_uuid,
        user_id=user_uuid,
    ).first()
    if owned_document is None:
        raise LookupError("document not found in tenant scope")

    rows = _scope_query(
        db,
        KnowledgeChunk,
        document_id=document_uuid,
        knowledge_base_id=kb_uuid,
        user_id=user_uuid,
    ).order_by(KnowledgeChunk.chunk_index).all()
    if not rows:
        raise ValueError("PostgreSQL 中没有可重建的 canonical chunks")

    if embedder is None or milvus is None:
        _, default_embedder, get_milvus_service = _dependencies()
        embedder = embedder or default_embedder
        milvus = milvus or get_milvus_service()

    chunks = [_canonical_chunk_values(row) for row in rows]
    embeddings = embedder([chunk["retrieval_content"] for chunk in chunks])
    if (
        not embeddings
        or len(embeddings) != len(chunks)
        or any(vector is None for vector in embeddings)
    ):
        raise RuntimeError("向量生成失败或数量不匹配")
    for chunk, vector in zip(chunks, embeddings):
        chunk["vector"] = vector

    deleted = milvus.delete_document_v2(
        user_id=str(user_uuid),
        knowledge_base_id=str(kb_uuid),
        document_id=str(document_uuid),
    )
    if deleted is False:
        raise RuntimeError("Milvus 文档删除失败")
    inserted = milvus.insert_chunks_v2(chunks)
    if inserted != len(chunks):
        raise RuntimeError(f"Milvus 写入数量不匹配: {inserted} != {len(chunks)}")
    return len(chunks)


def resume_document_ingestion(
    *,
    file_path: str,
    file_name: str,
    file_type: str,
    document_id: str,
    knowledge_base_id: str,
    user_id: str,
    db: Any,
    chunk_size: int = 800,
    docmind_service: Any = None,
    embedder: Optional[Callable[[List[str]], Any]] = None,
    milvus: Any = None,
    docmind_poll_interval: float = 5,
    docmind_max_wait: float = 300,
) -> Dict[str, Any]:
    """Create or resume the stable ingestion operation for one owned document."""
    document_uuid, kb_uuid, user_uuid = _scope_ids(
        document_id, knowledge_base_id, user_id
    )
    operation = _get_or_create_operation(
        db,
        document_id=document_uuid,
        knowledge_base_id=kb_uuid,
        user_id=user_uuid,
    )
    if operation is None:
        return _operation_result(None, message="文档不在当前 tenant scope 中")

    while True:
        operation = _locked_operation(
            db,
            document_id=document_uuid,
            knowledge_base_id=kb_uuid,
            user_id=user_uuid,
        )
        if operation is None:
            return _operation_result(None, message="ingestion operation 不存在")

        if operation.status == IngestionStatus.INDEXED:
            _, _, KnowledgeChunk = _models()
            count = _scope_query(
                db,
                KnowledgeChunk,
                document_id=document_uuid,
                knowledge_base_id=kb_uuid,
                user_id=user_uuid,
            ).count()
            db.rollback()  # release the row lock; this path is a read-only no-op
            return _operation_result(
                operation,
                success=True,
                message="文档已完成索引",
                document_count=count,
            )

        if operation.status == IngestionStatus.FAILED:
            db.rollback()
            return _operation_result(
                operation,
                message=operation.last_error or "ingestion 已失败",
            )

        if operation.status == IngestionStatus.PENDING:
            if docmind_service is None:
                DocMindService, _, _ = _dependencies()
                docmind_service = DocMindService()
            operation.attempt_count += 1
            operation.last_error = None
            operation.updated_at = datetime.utcnow()
            # Keep this row lock through submit so concurrent resumes cannot both submit.
            try:
                task_id = docmind_service.submit_job(file_path, file_name)
            except Exception as exc:
                task_id = None
                operation.last_error = f"DocMind 提交失败: {exc}"
            if not task_id:
                operation.last_error = operation.last_error or "文档提交失败，可重试"
                db.commit()
                return _operation_result(operation, message=operation.last_error)
            operation.external_task_id = str(task_id)
            operation.status = IngestionStatus.DOCMIND_RUNNING
            operation.last_error = None
            operation.updated_at = datetime.utcnow()
            try:
                # This is the first durable record of the third-party task id.
                db.commit()
            except Exception:
                db.rollback()
                raise
            continue

        if operation.status == IngestionStatus.DOCMIND_RUNNING:
            if docmind_service is None:
                DocMindService, _, _ = _dependencies()
                docmind_service = DocMindService()
            if not operation.external_task_id:
                operation.status = IngestionStatus.PENDING
                operation.last_error = "缺少可信的 DocMind task_id，将按 best-effort 重新提交"
                db.commit()
                continue
            outcome, error = _docmind_outcome(
                docmind_service,
                operation.external_task_id,
                poll_interval=docmind_poll_interval,
                max_wait=docmind_max_wait,
            )
            if outcome == "failed":
                operation.status = IngestionStatus.FAILED
                operation.last_error = error
                operation.finished_at = datetime.utcnow()
                db.commit()
                return _operation_result(operation, message=error)
            if outcome == "running":
                operation.last_error = error
                operation.updated_at = datetime.utcnow()
                db.commit()
                return _operation_result(operation, message=error)
            operation.status = IngestionStatus.DOCMIND_DONE
            operation.last_error = None
            operation.updated_at = datetime.utcnow()
            db.commit()
            continue

        if operation.status == IngestionStatus.DOCMIND_DONE:
            if docmind_service is None:
                DocMindService, _, _ = _dependencies()
                docmind_service = DocMindService()
            try:
                raw_layouts = collect_docmind_layouts(
                    docmind_service, operation.external_task_id
                )
                blocks = [
                    block
                    for index, value in enumerate(raw_layouts)
                    if (block := layout_to_block(value, index))
                ]
                if not blocks:
                    raise RuntimeError("DocMind 结果为空，可使用原 task_id 重试 get_result")
                chunks = StructureAwareChunker(max_chars=chunk_size).build_chunks(
                    blocks,
                    document_id=document_id,
                    knowledge_base_id=knowledge_base_id,
                    user_id=user_id,
                    filename=file_name,
                    file_type=file_type,
                )
                if not chunks:
                    raise RuntimeError("文档切分失败，可使用原 task_id 重试")

                _, _, KnowledgeChunk = _models()
                _scope_query(
                    db,
                    KnowledgeChunk,
                    document_id=document_uuid,
                    knowledge_base_id=kb_uuid,
                    user_id=user_uuid,
                ).delete(synchronize_session=False)
                for chunk in chunks:
                    db.add(KnowledgeChunk(
                        id=chunk["chunk_id"],
                        document_id=document_uuid,
                        knowledge_base_id=kb_uuid,
                        user_id=user_uuid,
                        filename=chunk["filename"],
                        file_type=chunk["file_type"],
                        chunk_index=chunk["chunk_index"],
                        page_start=chunk["page_start"],
                        page_end=chunk["page_end"],
                        heading=chunk["heading"],
                        section_path=chunk["section_path"],
                        original_content=chunk["original_content"],
                        retrieval_content=chunk["retrieval_content"],
                        content_hash=chunk["content_hash"],
                        previous_chunk_id=chunk["previous_chunk_id"],
                        next_chunk_id=chunk["next_chunk_id"],
                        parent_section_id=chunk["parent_section_id"],
                        block_id=chunk["block_id"],
                    ))
                operation.status = IngestionStatus.INDEX_PENDING
                operation.last_error = None
                operation.updated_at = datetime.utcnow()
                # Canonical replacement and INDEX_PENDING become durable together.
                db.commit()
            except Exception as exc:
                db.rollback()
                operation = _locked_operation(
                    db,
                    document_id=document_uuid,
                    knowledge_base_id=kb_uuid,
                    user_id=user_uuid,
                )
                if operation and operation.status == IngestionStatus.DOCMIND_DONE:
                    operation.last_error = str(exc)
                    operation.updated_at = datetime.utcnow()
                    db.commit()
                return _operation_result(operation, message=str(exc))
            continue

        if operation.status == IngestionStatus.INDEX_PENDING:
            try:
                count = rebuild_document_index(
                    user_id=user_id,
                    knowledge_base_id=knowledge_base_id,
                    document_id=document_id,
                    db=db,
                    embedder=embedder,
                    milvus=milvus,
                )
                operation.status = IngestionStatus.INDEXED
                operation.last_error = None
                operation.finished_at = datetime.utcnow()
                operation.updated_at = datetime.utcnow()
                db.commit()
                return _operation_result(
                    operation,
                    success=True,
                    message=f"成功处理 {count} 个结构化切片",
                    document_count=count,
                )
            except Exception as exc:
                db.rollback()
                operation = _locked_operation(
                    db,
                    document_id=document_uuid,
                    knowledge_base_id=kb_uuid,
                    user_id=user_uuid,
                )
                if operation and operation.status != IngestionStatus.INDEXED:
                    operation.status = IngestionStatus.INDEX_PENDING
                    operation.last_error = str(exc)
                    operation.updated_at = datetime.utcnow()
                    db.commit()
                return _operation_result(operation, message=str(exc))

        unknown_status = operation.status
        operation.status = IngestionStatus.FAILED
        operation.last_error = f"未知 ingestion 状态: {unknown_status}"
        operation.finished_at = datetime.utcnow()
        db.commit()
        return _operation_result(operation, message=operation.last_error)


def process_document_v2(**kwargs: Any) -> Dict[str, Any]:
    """Backward-compatible entry point; repeated calls resume the same operation."""
    return resume_document_ingestion(**kwargs)
