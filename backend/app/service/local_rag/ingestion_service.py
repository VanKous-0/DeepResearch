"""DocMind-to-PostgreSQL/Milvus V2 ingestion orchestration."""

from __future__ import annotations

from typing import Any, Dict, List
from uuid import UUID

from .ingestion import StructureAwareChunker, layout_to_block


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


def process_document_v2(
    *,
    file_path: str,
    file_name: str,
    file_type: str,
    document_id: str,
    knowledge_base_id: str,
    user_id: str,
    db: Any,
    chunk_size: int = 800,
) -> Dict[str, Any]:
    """Parse, structurally chunk, embed and persist a canonical V2 document."""
    try:
        from service.docmind_service import DocMindService
        from service.embedding_service import generate_embedding
        from service.milvus_service import get_milvus_service
        from models.knowledge import KnowledgeChunk
    except ImportError:  # pragma: no cover - package import mode
        from app.service.docmind_service import DocMindService
        from app.service.embedding_service import generate_embedding
        from app.service.milvus_service import get_milvus_service
        from app.models.knowledge import KnowledgeChunk

    result: Dict[str, Any] = {"success": False, "message": "", "document_count": 0}
    service = DocMindService()
    task_id = service.submit_job(file_path, file_name)
    if not task_id:
        result["message"] = "文档提交失败"
        return result
    if not service.wait_for_completion(task_id):
        result["message"] = "文档解析任务失败或超时"
        return result

    raw_layouts = collect_docmind_layouts(service, task_id)
    blocks = [block for index, value in enumerate(raw_layouts) if (block := layout_to_block(value, index))]
    if not blocks:
        result["message"] = "文档内容为空"
        return result
    chunks = StructureAwareChunker(max_chars=chunk_size).build_chunks(
        blocks,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
        user_id=user_id,
        filename=file_name,
        file_type=file_type,
    )
    if not chunks:
        result["message"] = "文档切分失败"
        return result
    embeddings = generate_embedding([chunk["retrieval_content"] for chunk in chunks])
    if not embeddings or len(embeddings) != len(chunks) or any(value is None for value in embeddings):
        result["message"] = "向量生成失败或数量不匹配"
        return result
    for chunk, vector in zip(chunks, embeddings):
        chunk["vector"] = vector

    document_uuid = UUID(str(document_id))
    kb_uuid = UUID(str(knowledge_base_id))
    user_uuid = UUID(str(user_id))
    # Re-index is scoped to this stable document identity only. Legacy collections
    # and other documents are never dropped.
    db.query(KnowledgeChunk).filter(
        KnowledgeChunk.document_id == document_uuid,
        KnowledgeChunk.knowledge_base_id == kb_uuid,
        KnowledgeChunk.user_id == user_uuid,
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
    db.flush()

    milvus = get_milvus_service()
    milvus.delete_document_v2(
        user_id=user_id,
        knowledge_base_id=knowledge_base_id,
        document_id=document_id,
    )
    milvus.insert_chunks_v2(chunks)
    result.update({
        "success": True,
        "message": f"成功处理 {len(chunks)} 个结构化切片",
        "document_count": len(chunks),
    })
    return result
