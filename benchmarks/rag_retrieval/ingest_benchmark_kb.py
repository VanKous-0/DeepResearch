"""Offline Local RAG V2 ingestion for the retrieval benchmark.

Reuses the production ingestion chain (DocMind -> StructureAwareChunker ->
PostgreSQL knowledge_chunks_v2 -> Milvus knowledge_chunks_v2) without starting
the FastAPI app and without touching existing business data:

  * a dedicated benchmark user (rag_bench_user) and knowledge base
    (rag_benchmark_kb) are created if absent;
  * data/*.pdf is ingested through app.service.local_rag.ingestion_service.

Run from the repository root:

    /home/xie/miniconda3/envs/deepresearch311/bin/python \
        benchmarks/rag_retrieval/ingest_benchmark_kb.py

The script is idempotent: documents whose durable ingestion operation is
INDEXED are skipped; a FAILED document is reported and left untouched so the
cause can be inspected. Writes benchmarks/rag_retrieval/benchmark_tenant.json
with the tenant ids consumed by build_dataset.py / run_benchmark.py.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / "backend" / "app"
DATA_DIR = REPO_ROOT / "data"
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
)
from models.user import User  # noqa: E402
from service.local_rag.ingestion_service import resume_document_ingestion  # noqa: E402

BENCH_USERNAME = "rag_bench_user"
BENCH_EMAIL = "rag_bench_user@benchmark.local"
BENCH_KB_NAME = "rag_benchmark_kb"
TENANT_FILE = OUT_DIR / "benchmark_tenant.json"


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
                description="Retrieval benchmark corpus (offline ingestion)",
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


def get_or_create_document(pdf: Path, kb: KnowledgeBase, user: User) -> Document:
    db = SessionLocal()
    try:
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
            print(f"[ingest] {pdf.name} already INDEXED, skipping", flush=True)
            return {"success": True, "message": "already indexed", "document_count": None}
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
                if last_result.get("message") == "already indexed":
                    if attached and attached.status != "completed":
                        attached.status = "completed"
                else:
                    if attached is not None:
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
        except Exception as exc:  # keep polling durable state across transient errors
            print(f"[ingest] {pdf.name} attempt={attempt} exception={exc}", flush=True)
            last_result = {"success": False, "message": str(exc), "status": "UNKNOWN"}
        finally:
            db.close()
        time.sleep(poll_interval)
    return last_result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--pdfs", nargs="*", default=None, help="subset of filenames to ingest")
    parser.add_argument("--docmind-poll-interval", type=int, default=10)
    parser.add_argument("--docmind-max-wait", type=int, default=300)
    parser.add_argument("--max-attempts", type=int, default=60)
    args = parser.parse_args()

    pdfs = sorted(args.data_dir.glob("*.pdf"))
    if args.pdfs:
        wanted = set(args.pdfs)
        pdfs = [p for p in pdfs if p.name in wanted]
    if not pdfs:
        print(f"[fatal] no PDFs found in {args.data_dir}", flush=True)
        return 2

    user = get_or_create_user()
    kb = get_or_create_kb(user)

    tenant = {
        "user_id": str(user.id),
        "knowledge_base_id": str(kb.id),
        "kb_name": kb.name,
        "documents": {},
    }
    failed = []
    for pdf in pdfs:
        document = get_or_create_document(pdf, kb, user)
        result = ingest_document(
            pdf,
            document,
            kb,
            user,
            poll_interval=args.docmind_poll_interval,
            max_wait=args.docmind_max_wait,
            max_attempts=args.max_attempts,
        )
        tenant["documents"][pdf.name] = {
            "document_id": str(document.id),
            "success": bool(result.get("success")),
            "message": result.get("message", ""),
            "document_count": result.get("document_count", 0),
        }
        TENANT_FILE.write_text(json.dumps(tenant, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not result.get("success"):
            failed.append(pdf.name)

    print(json.dumps(tenant, ensure_ascii=False, indent=2), flush=True)
    if failed:
        print(f"[fatal] ingestion failed for: {failed}", flush=True)
        return 1
    print("[done] all documents ingested; tenant metadata written to", TENANT_FILE, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
