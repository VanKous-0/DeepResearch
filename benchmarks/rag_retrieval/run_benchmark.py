"""Run the Local RAG retrieval ablation over the frozen query-gold dataset.

Modes (identical dataset, identical k, identical production retriever):

  A. dense_only     -> LocalRAGRetriever.retrieve_dense_only(query, final_top_k=k)
  B. hybrid         -> LocalRAGRetriever.retrieve_hybrid(query, apply_rerank=False, ...)
  C. hybrid_rerank  -> LocalRAGRetriever.retrieve_hybrid(query, apply_rerank=True, ...)

Evaluation is against the FINAL returned list (post diversity + neighbour
expansion), using `hit_chunk_id` — i.e. production behaviour. Neighbour
expansion content (`context_chunk_ids`) is reported only as informational
context recall and is not part of the core comparison.

The dataset hash is verified before any retrieval runs; the script refuses to
run on a modified dataset. No production code is changed.

Run:

    /home/xie/miniconda3/envs/deepresearch311/bin/python \
        benchmarks/rag_retrieval/run_benchmark.py
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import math
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / "backend" / "app"
OUT_DIR = Path(__file__).resolve().parent
RESULTS_DIR = OUT_DIR / "results"

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from service.local_rag import LocalRAGConfig, LocalRAGRetriever  # noqa: E402
from service.local_rag.retrieval import SQLAlchemyChunkRepository  # noqa: E402

import benchmark_reranker  # noqa: E402

MODES = ("dense_only", "hybrid", "hybrid_rerank")

MODE_METHODS = {
    "dense_only": "retrieve_dense_only",
    "hybrid": "retrieve_hybrid_no_rerank",
    "hybrid_rerank": "retrieve_hybrid_rerank",
}


def load_dataset(path: Path):
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def verify_hash(path: Path):
    hash_file = path.with_suffix(path.suffix + ".sha256")
    if not hash_file.exists():
        raise SystemExit(f"[fatal] missing frozen hash {hash_file}; dataset integrity unknown")
    expected = hash_file.read_text(encoding="utf-8").split()[0]
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(
            f"[fatal] dataset hash mismatch: dataset.jsonl was modified after freezing "
            f"(expected {expected}, got {actual}). Refusing to run."
        )
    return actual


def run_mode(retriever, record, mode, k, user_id, kb_id):
    query = record["query"]
    if mode == "dense_only":
        return retriever.retrieve_dense_only(
            query, user_id=user_id, knowledge_base_id=kb_id, final_top_k=k
        )
    if mode == "hybrid":
        return retriever.retrieve_hybrid(
            query, user_id=user_id, knowledge_base_id=kb_id,
            apply_rerank=False, final_top_k=k,
        )
    return retriever.retrieve_hybrid(
        query, user_id=user_id, knowledge_base_id=kb_id,
        apply_rerank=True, final_top_k=k,
    )


def summarize_hits(record, results, k):
    gold_chunks = {str(value) for value in record["gold_chunk_ids"]}
    gold_docs = {str(record["gold_document_id"])}
    context_chunks = {str(value) for value in record.get("context_chunk_ids", [])}

    hit_chunk_ids = [str(item.get("hit_chunk_id") or item.get("chunk_id") or "") for item in results[:k]]
    document_ids = [str(item.get("document_id") or "") for item in results[:k]]
    context_ids = {
        str(cid) for item in results[:k] for cid in (item.get("context_chunk_ids") or [])
    }

    hits = [cid for cid in hit_chunk_ids if cid in gold_chunks]
    chunk_hit_flags = [1 if cid in gold_chunks else 0 for cid in hit_chunk_ids]
    first_rank = next((index for index, flag in enumerate(chunk_hit_flags, 1) if flag), None)

    recall = len(set(hit_chunk_ids) & gold_chunks) / len(gold_chunks) if gold_chunks else 0.0
    doc_recall = 1.0 if (set(document_ids) & gold_docs) else 0.0
    mrr = (1.0 / first_rank) if first_rank else 0.0
    dcg = sum(flag / math.log2(index + 1) for index, flag in enumerate(chunk_hit_flags, 1))
    ideal_hits = min(len(gold_chunks), k)
    ideal_dcg = sum(1.0 / math.log2(index + 1) for index in range(1, ideal_hits + 1))
    ndcg = (dcg / ideal_dcg) if ideal_dcg else 0.0
    # informational: whether the gold chunk appears among expanded context of ANY returned hit
    context_recall = (
        len(context_ids & gold_chunks) / len(gold_chunks) if gold_chunks else 0.0
    )

    return {
        "hit": bool(hits),
        "hit_count": len(set(hit_chunk_ids) & gold_chunks),
        "gold_count": len(gold_chunks),
        "first_gold_rank": first_rank,
        "recall_at_k": round(recall, 4),
        "mrr_contribution": round(mrr, 4),
        "ndcg_at_k": round(ndcg, 4),
        "document_recall_at_k": round(doc_recall, 4),
        "context_recall_informational": round(context_recall, 4),
        "ranked_hit_chunk_ids": hit_chunk_ids,
        "ranked_document_ids": document_ids,
        "context_chunk_ids_expected": sorted(context_chunks) if context_chunks else [],
    }


def aggregate(per_query):
    count = len(per_query)
    if not count:
        return {}
    mean = lambda key: round(sum(item[key] for item in per_query) / count, 4)
    success = sum(1 for item in per_query if item["hit"])
    ranks = Counter()
    for item in per_query:
        rank = item["first_gold_rank"]
        if rank is None:
            ranks["missed"] += 1
        elif rank == 1:
            ranks["1"] += 1
        elif rank <= 3:
            ranks["2-3"] += 1
        elif rank <= 8:
            ranks["4-8"] += 1
        else:
            ranks["missed"] += 1
    return {
        "queries": count,
        "recall_at_k": mean("recall_at_k"),
        "mrr": mean("mrr_contribution"),
        "ndcg_at_k": mean("ndcg_at_k"),
        "document_recall_at_k": mean("document_recall_at_k"),
        "context_recall_informational": mean("context_recall_informational"),
        "successful_queries": success,
        "failed_queries": count - success,
        "gold_rank_distribution": dict(sorted(ranks.items())),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=OUT_DIR / "dataset.jsonl")
    parser.add_argument("--user-id", default=None)
    parser.add_argument("--knowledge-base-id", default=None)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--limit", type=int, default=None, help="evaluate only the first N samples")
    parser.add_argument(
        "--reranker",
        choices=("production", "benchmark"),
        default="benchmark",
        help="production = production DashScopeReranker (gte-rerank, currently 403 in this "
             "environment and falls back); benchmark = DashScopeBenchmarkReranker "
             "(gte-rerank-v2, verified working)",
    )
    parser.add_argument("--outdir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args()

    digest = verify_hash(args.dataset)
    records = load_dataset(args.dataset)
    if args.limit:
        records = records[: args.limit]

    tenant_file = OUT_DIR / "benchmark_tenant.json"
    tenant = json.loads(tenant_file.read_text(encoding="utf-8")) if tenant_file.exists() else {}
    user_id = args.user_id or tenant.get("user_id")
    kb_id = args.knowledge_base_id or tenant.get("knowledge_base_id")
    if not user_id or not kb_id:
        print("[fatal] --user-id / --knowledge-base-id are required", flush=True)
        return 2

    repository = SQLAlchemyChunkRepository()
    corpus = repository.list_chunks(user_id=user_id, knowledge_base_id=kb_id)
    if not corpus:
        print("[fatal] tenant corpus is empty; run ingest_benchmark_kb.py first", flush=True)
        return 2

    retriever = LocalRAGRetriever(
        reranker=(
            benchmark_reranker.DashScopeBenchmarkReranker()
            if args.reranker == "benchmark"
            else None
        )
    )
    config = retriever.config
    config_snapshot = dataclasses.asdict(config)
    reranker_info = {
        "adapter": (
            "DashScopeBenchmarkReranker (benchmark-local, direct TextReRank call)"
            if args.reranker == "benchmark"
            else "production DashScopeReranker (llama_index DashScopeRerank)"
        ),
        "model": os.getenv("BENCHMARK_RERANK_MODEL", "gte-rerank-v2")
        if args.reranker == "benchmark"
        else "gte-rerank",
    }

    args.outdir.mkdir(parents=True, exist_ok=True)
    mode_results = {}
    for mode in args.modes:
        per_query = []
        print(f"[mode] {mode} ({len(records)} queries, k={args.k})", flush=True)
        for index, record in enumerate(records, 1):
            try:
                results = run_mode(retriever, record, mode, args.k, user_id, kb_id)
            except Exception as exc:
                print(f"[error] {mode} {record['sample_id']} raised {type(exc).__name__}: {exc}",
                      flush=True)
                results = []
            summary = summarize_hits(record, results, args.k)
            observation = dict(retriever.last_observation or {})
            per_query.append({
                "sample_id": record["sample_id"],
                "query": record["query"],
                "query_type": record["query_type"],
                "gold_document_id": record["gold_document_id"],
                "gold_chunk_ids": record["gold_chunk_ids"],
                "context_chunk_ids": record.get("context_chunk_ids", []),
                "returned": [
                    {
                        "rank": rank,
                        "chunk_id": str(item.get("hit_chunk_id") or item.get("chunk_id") or ""),
                        "document_id": str(item.get("document_id") or ""),
                        "chunk_index": item.get("chunk_index"),
                        "retrieval_channels": item.get("retrieval_channels", []),
                        "dense_score": item.get("dense_score"),
                        "bm25_score": item.get("bm25_score"),
                        "fusion_score": item.get("fusion_score"),
                        "rerank_score": item.get("rerank_score"),
                    }
                    for rank, item in enumerate(results[: args.k], 1)
                ],
                **summary,
                "observation": observation,
            })
            if index % 5 == 0 or index == len(records):
                print(f"  [{mode}] {index}/{len(records)} done", flush=True)
        overall = aggregate(per_query)
        by_type = {
            qtype: aggregate([item for item in per_query if item["query_type"] == qtype])
            for qtype in sorted({item["query_type"] for item in per_query})
        }
        payload = {
            "mode": mode,
            "environment": {
                "dataset_sha256": digest,
                "dataset_samples": len(records),
                "top_k": args.k,
                "config": config_snapshot,
                "reranker": reranker_info,
                "corpus": {
                    "chunks": len(corpus),
                    "documents": len({c["document_id"] for c in corpus}),
                    "documents_by_name": {
                        name: sum(1 for c in corpus if c["filename"] == name)
                        for name in sorted({c["filename"] for c in corpus})
                    },
                },
                "rerank_fallback_queries": [
                    item["sample_id"] for item in per_query
                    if item["observation"].get("rerank_fallback_used")
                ],
            },
            "metrics": overall,
            "by_query_type": by_type,
            "missed_queries": [
                {
                    "sample_id": item["sample_id"],
                    "query": item["query"],
                    "query_type": item["query_type"],
                    "gold_chunk_ids": item["gold_chunk_ids"],
                    "returned_chunk_ids": item["ranked_hit_chunk_ids"],
                }
                for item in per_query if not item["hit"]
            ],
            "per_query": per_query,
        }
        mode_results[mode] = payload
        out_file = args.outdir / f"{mode}.json"
        out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[wrote] {out_file}", flush=True)

    summary = {
        "modes": args.modes,
        "k": args.k,
        "dataset_sha256": digest,
        "comparison": {
            mode: {key: mode_results[mode]["metrics"][key]
                   for key in ("recall_at_k", "mrr", "ndcg_at_k", "document_recall_at_k",
                               "successful_queries", "failed_queries")}
            for mode in args.modes
        },
        "by_query_type": {
            mode: mode_results[mode]["by_query_type"] for mode in args.modes
        },
    }
    (args.outdir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("[summary]", flush=True)
    print(json.dumps(summary["comparison"], ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
