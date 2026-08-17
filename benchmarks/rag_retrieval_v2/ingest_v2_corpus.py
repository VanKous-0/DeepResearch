"""Benchmark V2 corpus ingestion (offline, production chain).

Reuses the production Local RAG V2 ingestion chain
(DocMind -> StructureAwareChunker -> PostgreSQL knowledge_chunks_v2 ->
Milvus knowledge_chunks_v2) for the 32 frozen corpus PDFs under
data/rag_benchmark_v2 (the "集智" digest collection is excluded by the frozen
corpus rule). No production code is modified.

Tenant: dedicated `rag_bench_v2_user` / `rag_benchmark_v2_kb` (separate from the
V1 benchmark tenant). The run is resumable and idempotent:

  * documents already INDEXED are skipped;
  * documents whose durable operation is FAILED are reported and skipped
    (use --reset-failed to ingest them under a fresh document row);
  * per-document state is persisted incrementally to
    benchmarks/rag_retrieval_v2/benchmark_tenant_v2.json.

Run:

    /home/xie/miniconda3/envs/deepresearch311/bin/python \
        benchmarks/rag_retrieval_v2/ingest_v2_corpus.py
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections import Counter, defaultdict
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / "backend" / "app"
CORPUS_DIR = REPO_ROOT / "data" / "rag_benchmark_v2"
OUT_DIR = Path(__file__).resolve().parent

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from core.database import SessionLocal  # noqa: E402
from core.security import get_password_hash  # noqa: E402
from models.knowledge import (  # noqa: E402
    Document,
    DocumentIngestionOperation,
    KnowledgeBase,
    KnowledgeChunk,
)
from models.user import User  # noqa: E402
from service.local_rag.ingestion_service import resume_document_ingestion  # noqa: E402

BENCH_USERNAME = "rag_bench_v2_user"
BENCH_EMAIL = "rag_bench_v2_user@benchmark.local"
BENCH_KB_NAME = "rag_benchmark_v2_kb"
TENANT_FILE = OUT_DIR / "benchmark_tenant_v2.json"


def get_or_create_user() -> User:
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == BENCH_EMAIL).first()
        if user is None:
            user = User(
                username=BENCH_USERNAME,
                email=BENCH_EMAIL,
                hashed_password=get_password_hash(uuid.uuid4().hex),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            print(f"[user] created {user.id} ({user.username})", flush=True)
        else:
            print(f"[user] exists {user.id} ({user.username})", flush=True)
        return user
    finally:
        db.close()


def get_or_create_kb(user: User) -> KnowledgeBase:
    db = SessionLocal()
    try:
        kb = db.query(KnowledgeBase).filter(
            KnowledgeBase.user_id == user.id,
            KnowledgeBase.name == BENCH_KB_NAME,
        ).first()
        if kb is None:
            kb = KnowledgeBase(
                user_id=user.id,
                name=BENCH_KB_NAME,
                description="Benchmark V2 retrieval corpus (offline ingestion)",
                document_count=0,
            )
            db.add(kb)
            db.commit()
            db.refresh(kb)
            print(f"[kb] created {kb.id} ({kb.name})", flush=True)
        else:
            print(f"[kb] exists {kb.id} ({kb.name})", flush=True)
        return kb
    finally:
        db.close()


def get_or_create_document(pdf: Path, kb: KnowledgeBase, user: User, force_new: bool) -> Document:
    db = SessionLocal()
    try:
        if force_new:
            document = None
        else:
            document = db.query(Document).filter(
                Document.knowledge_base_id == kb.id,
                Document.user_id == user.id,
                Document.filename == pdf.name,
            ).first()
        if document is None:
            document = Document(
                id=uuid.uuid4(),
                knowledge_base_id=kb.id,
                user_id=user.id,
                filename=pdf.name,
                file_type="pdf",
                file_size=pdf.stat().st_size,
                file_path=str(pdf.resolve()),
                status="pending",
            )
            db.add(document)
            db.commit()
            db.refresh(document)
            print(f"[doc] created {document.id} ({pdf.name})", flush=True)
        else:
            print(f"[doc] exists {document.id} ({pdf.name})", flush=True)
        return document
    finally:
        db.close()


def ingest_document(
    pdf: Path,
    document: Document,
    kb: KnowledgeBase,
    user: User,
    *,
    poll_interval: int,
    max_wait: int,
    max_attempts: int,
) -> dict:
    db = SessionLocal()
    try:
        operation = (
            db.query(DocumentIngestionOperation)
            .filter(DocumentIngestionOperation.document_id == document.id)
            .first()
        )
        if operation is not None and operation.status == "INDEXED":
            count = db.query(KnowledgeChunk).filter(
                KnowledgeChunk.document_id == document.id
            ).count()
            print(f"[ingest] {pdf.name} already INDEXED, skipping ({count} chunks)", flush=True)
            attached = db.query(Document).filter(Document.id == document.id).first()
            if attached is not None and attached.status != "completed":
                attached.status = "completed"
                attached.chunk_count = count
                db.commit()
            return {"success": True, "message": "already indexed", "document_count": count}
        if operation is not None and operation.status == "FAILED":
            return {"success": False, "message": f"operation FAILED: {operation.last_error}"}
    finally:
        db.close()

    last_result = {"success": False, "message": "not started"}
    for attempt in range(1, max_attempts + 1):
        db = SessionLocal()
        try:
            last_result = resume_document_ingestion(
                file_path=str(pdf.resolve()),
                file_name=pdf.name,
                file_type="pdf",
                document_id=str(document.id),
                knowledge_base_id=str(kb.id),
                user_id=str(user.id),
                db=db,
                docmind_poll_interval=poll_interval,
                docmind_max_wait=max_wait,
            )
            print(
                f"[ingest] {pdf.name} attempt={attempt} status={last_result.get('status')} "
                f"message={last_result.get('message')}",
                flush=True,
            )
            if last_result.get("success"):
                attached = db.query(Document).filter(Document.id == document.id).first()
                if attached is not None and last_result.get("message") != "already indexed":
                    attached.status = "completed"
                    attached.chunk_count = last_result.get("document_count", 0)
                    attached.error_message = None
                    db.commit()
                return last_result
            if last_result.get("status") == "FAILED":
                attached = db.query(Document).filter(Document.id == document.id).first()
                if attached is not None:
                    attached.status = "failed"
                    attached.error_message = last_result.get("message")
                    db.commit()
                return last_result
        except Exception as exc:  # transient errors: keep polling durable state
            print(f"[ingest] {pdf.name} attempt={attempt} exception={exc}", flush=True)
            last_result = {"success": False, "message": str(exc), "status": "UNKNOWN"}
        finally:
            db.close()
        time.sleep(poll_interval)
    return last_result


def collect_pdfs() -> list[Path]:
    pdfs = sorted(path for path in CORPUS_DIR.rglob("*.pdf") if path.is_file())
    return [p for p in pdfs if "合集" not in p.name]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdfs", nargs="*", default=None, help="subset of relative paths to ingest")
    parser.add_argument("--docmind-poll-interval", type=int, default=15)
    parser.add_argument("--docmind-max-wait", type=int, default=600)
    parser.add_argument("--max-attempts", type=int, default=60)
    parser.add_argument("--reset-failed", action="store_true",
                        help="ingest FAILED documents under a fresh document row")
    args = parser.parse_args()

    pdfs = collect_pdfs()
    if not pdfs:
        print(f"[fatal] no PDFs found under {CORPUS_DIR}", flush=True)
        return 2
    print(f"[corpus] {len(pdfs)} PDFs selected (excluded 合集 digest collection)", flush=True)
    if args.pdfs:
        wanted = set(args.pdfs)
        pdfs = [p for p in pdfs if str(p.relative_to(CORPUS_DIR)) in wanted
                or p.name in wanted]
        print(f"[corpus] subset: {len(pdfs)} PDFs", flush=True)

    user = get_or_create_user()
    kb = get_or_create_kb(user)

    tenant = {
        "user_id": str(user.id),
        "knowledge_base_id": str(kb.id),
        "kb_name": kb.name,
        "documents": {},
    }
    if TENANT_FILE.exists():
        try:
            previous = json.loads(TENANT_FILE.read_text(encoding="utf-8"))
            if previous.get("knowledge_base_id") == str(kb.id):
                tenant = previous
                tenant.setdefault("documents", {})
        except (ValueError, KeyError):
            pass

    failed = []
    for pdf in pdfs:
        rel = str(pdf.relative_to(CORPUS_DIR))
        force_new = args.reset_failed and tenant.get("documents", {}).get(rel, {}).get("success") is False
        document = get_or_create_document(pdf, kb, user, force_new=force_new)
        result = ingest_document(
            pdf, document, kb, user,
            poll_interval=args.docmind_poll_interval,
            max_wait=args.docmind_max_wait,
            max_attempts=args.max_attempts,
        )
        tenant["documents"][rel] = {
            "document_id": str(document.id),
            "directory": rel.split("/")[0] if "/" in rel else "",
            "success": bool(result.get("success")),
            "status": result.get("status"),
            "message": result.get("message", ""),
            "document_count": result.get("document_count", 0),
        }
        TENANT_FILE.write_text(json.dumps(tenant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not result.get("success"):
            failed.append(rel)
        print(f"[done] {rel}: success={result.get('success')} chunks={result.get('document_count')}",
              flush=True)

    # ---- report ----
    per_doc = tenant["documents"]
    success_docs = [rel for rel, info in per_doc.items() if info["success"]]
    failed_docs = [rel for rel, info in per_doc.items() if not info["success"]]
    total_chunks = sum(int(info["document_count"]) for info in per_doc.values() if info["success"])

    by_dir: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for rel in sorted(per_doc):
        info = per_doc[rel]
        by_dir[info["directory"]].append((rel, int(info["document_count"]) if info["success"] else 0))

    report = {
        "corpus_rule": "frozen corpus = 32 PDFs under data/rag_benchmark_v2, "
                       "excluding cn_candidate/2025年中国信通院“集智”蓝皮书合集0327…pdf",
        "tenant": {"user_id": tenant["user_id"], "knowledge_base_id": tenant["knowledge_base_id"]},
        "summary": {
            "selected_pdfs": len(pdfs),
            "success_pdfs": len(success_docs),
            "failed_pdfs": len(failed_docs),
            "total_chunks": total_chunks,
        },
        "by_directory": {
            directory: {
                "pdfs": len(items),
                "chunks": sum(count for _, count in items),
            }
            for directory, items in sorted(by_dir.items())
        },
        "failed_documents": [
            {"rel_path": rel, "document_id": per_doc[rel]["document_id"],
             "message": per_doc[rel]["message"]}
            for rel in failed_docs
        ],
        "documents": per_doc,
    }
    (OUT_DIR / "ingestion_v2_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("\n===== INGESTION V2 SUMMARY =====", flush=True)
    print(f"selected={len(pdfs)} success={len(success_docs)} failed={len(failed_docs)} "
          f"total_chunks={total_chunks}", flush=True)
    for directory, items in sorted(by_dir.items()):
        print(f"  {directory}: pdfs={len(items)} chunks={sum(c for _, c in items)}", flush=True)
    if failed_docs:
        print("failed:", flush=True)
        for rel in failed_docs:
            print(f"  - {rel}: {per_doc[rel]['message']}", flush=True)
    else:
        print("failed: none", flush=True)
    print(f"[wrote] {OUT_DIR / 'ingestion_v2_report.json'}", flush=True)
    return 1 if failed_docs else 0


if __name__ == "__main__":
    raise SystemExit(main())
