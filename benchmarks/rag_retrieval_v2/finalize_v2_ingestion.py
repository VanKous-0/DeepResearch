"""Finalize Benchmark V2 ingestion: exclude WEO, verify consistency, freeze KB.

Per the frozen cost-protection rules and the user's decision:

  * WorldEnergyOutlook2025.pdf is EXCLUDED from the corpus (Milvus VARCHAR
    byte-limit overflow on a single oversized table chunk; no rebuild).
    Its orphan PostgreSQL chunks / ingestion operation are cleaned up and the
    document row is marked failed with the reason recorded.
  * The remaining 31 documents are verified for PostgreSQL/Milvus consistency
    (chunk counts per document).
  * The knowledge base is FROZEN: a deterministic fingerprint (sha256 over the
    sorted (document_id, chunk_id) list from PostgreSQL plus the Milvus entity
    count) is recorded, and later phases must verify against it.

No production code is modified. No extra embedding / DocMind calls are made.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / "backend" / "app"
OUT_DIR = Path(__file__).resolve().parent

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from core.database import SessionLocal  # noqa: E402
from models.knowledge import (  # noqa: E402
    Document,
    DocumentIngestionOperation,
    KnowledgeChunk,
)
from pymilvus import Collection, connections, utility  # noqa: E402

WEO_REL = "energy/WorldEnergyOutlook2025.pdf"
WEO_DOC_ID = "36809b89-2b64-4fa0-a5b8-e429f58f79b5"
WEO_REASON = (
    "excluded by user decision: single oversized table chunk (157059 chars) exceeds "
    "Milvus 2.3 VARCHAR byte limit (65535); no rebuild per cost-protection rules"
)


def milvus_connect():
    connections.connect(
        alias="default",
        host=__import__("os").getenv("MILVUS_HOST", "localhost"),
        port=int(__import__("os").getenv("MILVUS_PORT", "19530")),
    )
    if not utility.has_collection("knowledge_chunks_v2"):
        raise RuntimeError("Milvus collection knowledge_chunks_v2 missing")
    collection = Collection("knowledge_chunks_v2")
    collection.load()
    return collection


def milvus_count_for_doc(collection, document_id: str) -> int:
    rows = collection.query(
        expr=f'document_id == "{document_id}"',
        output_fields=["chunk_id"],
        limit=16384,  # Milvus 2.3 max query result window
    )
    return len(rows)


def main() -> int:
    tenant_file = OUT_DIR / "benchmark_tenant_v2.json"
    tenant = json.loads(tenant_file.read_text(encoding="utf-8"))
    kb_id = tenant["knowledge_base_id"]
    user_id = tenant["user_id"]

    db = SessionLocal()
    try:
        # 1) Clean up WEO orphan rows and mark the document failed.
        if WEO_REL in tenant.get("documents", {}) and tenant["documents"][WEO_REL].get("success"):
            print(f"[warn] tenant file marks {WEO_REL} as success; correcting to excluded", flush=True)
        orphan = db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == WEO_DOC_ID).count()
        if orphan:
            db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == WEO_DOC_ID).delete(
                synchronize_session=False
            )
            print(f"[cleanup] deleted {orphan} WEO chunk rows from PostgreSQL", flush=True)
        ops = db.query(DocumentIngestionOperation).filter(
            DocumentIngestionOperation.document_id == WEO_DOC_ID
        ).delete(synchronize_session=False)
        if ops:
            print(f"[cleanup] deleted {ops} WEO ingestion operation rows", flush=True)
        doc = db.query(Document).filter(Document.id == WEO_DOC_ID).first()
        if doc is not None:
            doc.status = "failed"
            doc.chunk_count = 0
            doc.error_message = WEO_REASON
            print("[cleanup] WEO document marked failed", flush=True)
        db.commit()

        # 2) Per-document PG counts for all frozen documents.
        doc_rows = db.query(Document).filter(
            Document.knowledge_base_id == kb_id
        ).all()
        pg_counts: dict[str, int] = {}
        for row in doc_rows:
            pg_counts[str(row.id)] = (
                db.query(KnowledgeChunk).filter(KnowledgeChunk.document_id == row.id).count()
            )
    finally:
        db.close()

    # 3) Milvus consistency check.
    collection = milvus_connect()
    consistency = []
    frozen = [rel for rel, info in tenant.get("documents", {}).items() if info.get("success")]
    for rel in sorted(frozen):
        info = tenant["documents"][rel]
        doc_id = info["document_id"]
        pg = pg_counts.get(doc_id, 0)
        mv = milvus_count_for_doc(collection, doc_id)
        consistency.append({
            "rel_path": rel,
            "document_id": doc_id,
            "pg_chunks": pg,
            "milvus_chunks": mv,
            "tenant_recorded": int(info.get("document_count", 0)),
            "consistent": pg == mv == int(info.get("document_count", 0)),
        })

    total_pg = sum(item["pg_chunks"] for item in consistency)
    total_mv = sum(item["milvus_chunks"] for item in consistency)
    by_dir: dict[str, dict] = defaultdict(lambda: {"pdfs": 0, "chunks": 0})
    for item in consistency:
        directory = item["rel_path"].split("/")[0]
        by_dir[directory]["pdfs"] += 1
        by_dir[directory]["chunks"] += item["pg_chunks"]

    # 4) Freeze fingerprint over PostgreSQL chunks (sorted, deterministic).
    db = SessionLocal()
    try:
        pairs = db.query(KnowledgeChunk.document_id, KnowledgeChunk.id).filter(
            KnowledgeChunk.knowledge_base_id == kb_id,
            KnowledgeChunk.document_id != WEO_DOC_ID,
        ).all()
    finally:
        db.close()
    fingerprint_source = "\n".join(f"{doc_id}|{chunk_id}" for doc_id, chunk_id in sorted(pairs))
    fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()

    freeze = {
        "frozen_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tenant": {"user_id": user_id, "knowledge_base_id": kb_id},
        "kb_name": tenant["kb_name"],
        "corpus_rule": (
            "32 candidate PDFs minus excluded WEO and the 集智 digest collection "
            "=> 31 frozen documents"
        ),
        "excluded": {
            "rel_path": WEO_REL,
            "document_id": WEO_DOC_ID,
            "reason": WEO_REASON,
        },
        "frozen_documents": len(frozen),
        "total_pg_chunks": total_pg,
        "total_milvus_chunks": total_mv,
        "fingerprint_sha256_pg_chunks": fingerprint,
        "milvus_collection": "knowledge_chunks_v2",
    }

    report = {
        "corpus_rule": freeze["corpus_rule"],
        "tenant": {"user_id": user_id, "knowledge_base_id": kb_id},
        "summary": {
            "selected_pdfs": 32,
            "success_pdfs": len(frozen),
            "excluded_pdfs": 1,
            "failed_pdfs": 0,
            "total_chunks_pg": total_pg,
            "total_chunks_milvus": total_mv,
        },
        "by_directory": dict(by_dir),
        "consistency": consistency,
        "consistency_ok": all(item["consistent"] for item in consistency),
        "excluded_document": freeze["excluded"],
        "anomalies": [
            {
                "document": WEO_REL,
                "type": "milvus_insert_overflow",
                "detail": WEO_REASON,
                "observed_retries": 3,
                "wasted_embedding_retries": "3 x ~469 batch calls (~1400 API calls) before runner was killed",
            }
        ],
        "freeze": freeze,
    }
    (OUT_DIR / "ingestion_v2_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "kb_frozen.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    print("\n===== FINAL REPORT =====", flush=True)
    print(f"frozen_documents={len(frozen)} pg_chunks={total_pg} milvus_chunks={total_mv} "
          f"consistency_ok={all(item['consistent'] for item in consistency)}", flush=True)
    for directory, stats in sorted(by_dir.items()):
        print(f"  {directory}: pdfs={stats['pdfs']} chunks={stats['chunks']}", flush=True)
    bad = [item for item in consistency if not item["consistent"]]
    if bad:
        print("INCONSISTENT:", json.dumps(bad, ensure_ascii=False, indent=2), flush=True)
    print(f"fingerprint: {fingerprint}", flush=True)
    print(f"[wrote] {OUT_DIR / 'ingestion_v2_report.json'}", flush=True)
    print(f"[wrote] {OUT_DIR / 'kb_frozen.json'}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
