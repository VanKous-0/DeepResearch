"""Benchmark V2 — five-mode retrieval ablation over the frozen dataset.

Modes (same frozen dataset, same tenant/KB, same k=8, production components):

  A. dense_only                     retrieve_dense_only()
  B. bm25_only                      production OkapiBM25 + production diversity (ablation adapter)
  C. hybrid                          retrieve_hybrid(apply_rerank=False)   [PRIMARY]
  D. hybrid_gte_rerank_v2            retrieve_hybrid(apply_rerank=True) + gte-rerank-v2
  E. hybrid_qwen3_rerank             retrieve_hybrid(apply_rerank=True) + qwen3-rerank

Fairness: identical config (dense pool 25 / bm25 pool 25 / RRF k=60 / fusion
pool 40 / final k=8), identical RRF candidate pool for D and E, identical
tenant filter, identical query text. Query embeddings are cached once and
reused across all modes. Any reranker API failure / fallback / retry is
recorded per query; a reranker arm's query that fell back is EXCLUDED from that
arm's metric aggregates and reported separately (never counted as a genuine
rerank result).

Outputs: results/<mode>.json (per-query detail + counters) and
         results/query_embeddings_cache.json
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_ROOT = REPO_ROOT / "backend" / "app"
V2_DIR = Path(__file__).resolve().parents[1]
RESULTS_DIR = V2_DIR / "results"
sys.path.insert(0, str(Path(__file__).resolve().parent))

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import common_v2 as cv  # noqa: E402
import reranker_v2  # noqa: E402
from service.local_rag import LocalRAGConfig, LocalRAGRetriever  # noqa: E402
from service.local_rag.retrieval import SQLAlchemyChunkRepository  # noqa: E402

MODES = ("dense_only", "bm25_only", "hybrid", "hybrid_gte_rerank_v2", "hybrid_qwen3_rerank")
K = 8


def load_dataset(path: Path) -> list[dict]:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def verify_dataset(dataset_path: Path):
    hash_file = dataset_path.with_suffix(dataset_path.suffix + ".sha256")
    if not hash_file.exists():
        raise SystemExit(f"[fatal] missing frozen hash {hash_file}")
    expected = hash_file.read_text(encoding="utf-8").split()[0]
    actual = hashlib.sha256(dataset_path.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit("[fatal] dataset hash mismatch — frozen dataset was modified")
    return actual


class EmbeddingCache:
    def __init__(self, path: Path):
        self.path = path
        self.cache: dict[str, list[float]] = {}
        if path.exists():
            self.cache = json.loads(path.read_text(encoding="utf-8"))
        self.hits = 0
        self.misses = 0

    def __call__(self, text: str):
        if text in self.cache:
            self.hits += 1
            return self.cache[text]
        from service.embedding_service import generate_embedding
        vector = generate_embedding(text)
        if not vector:
            raise RuntimeError("embedding failed")
        self.cache[text] = vector
        self.misses += 1
        self.persist()
        return vector

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.cache), encoding="utf-8")


class MemoRepository:
    def __init__(self, inner: SQLAlchemyChunkRepository):
        self.inner = inner
        self._cache: dict[tuple, list[dict]] = {}

    def list_chunks(self, *, user_id, knowledge_base_id):
        key = (user_id, knowledge_base_id)
        if key not in self._cache:
            self._cache[key] = self.inner.list_chunks(user_id=user_id, knowledge_base_id=knowledge_base_id)
        return self._cache[key]

    def document_chunks(self, *, user_id, knowledge_base_id, document_id):
        return [c for c in self.list_chunks(user_id=user_id, knowledge_base_id=knowledge_base_id)
                if c["document_id"] == document_id]


def per_query_metrics(record: dict, results: list[dict], k: int) -> dict:
    gold_chunks = {str(v) for v in record["gold_chunk_ids"]}
    gold_docs = {str(record["gold_document_id"])}
    hit_ids = [str(item.get("hit_chunk_id") or item.get("chunk_id") or "") for item in results[:k]]
    doc_ids = [str(item.get("document_id") or "") for item in results[:k]]
    flags = [1 if cid in gold_chunks else 0 for cid in hit_ids]
    hits = [cid for cid in hit_ids if cid in gold_chunks]
    recall = len(set(hit_ids) & gold_chunks) / len(gold_chunks) if gold_chunks else 0.0
    first = next((i for i, f in enumerate(flags, 1) if f), None)
    mrr = 1.0 / first if first else 0.0
    dcg = sum(f / __import__("math").log2(i + 1) for i, f in enumerate(flags, 1))
    ideal = min(len(gold_chunks), k)
    ideal_dcg = sum(1.0 / __import__("math").log2(i + 1) for i in range(1, ideal + 1))
    ndcg = dcg / ideal_dcg if ideal_dcg else 0.0
    doc_recall = 1.0 if (set(doc_ids) & gold_docs) else 0.0
    gold_ranks = {}
    for gid in sorted(gold_chunks):
        rank = next((i for i, cid in enumerate(hit_ids, 1) if cid == gid), None)
        gold_ranks[gid] = rank
    return {
        "hit": bool(hits),
        "hit_count": len(set(hit_ids) & gold_chunks),
        "gold_count": len(gold_chunks),
        "first_gold_rank": first,
        "gold_ranks": gold_ranks,
        "recall_at_1": 1.0 if first == 1 else 0.0,
        "recall_at_3": 1.0 if first and first <= 3 else 0.0,
        "recall_at_8": round(recall, 4),
        "mrr": round(mrr, 4),
        "ndcg_at_8": round(ndcg, 4),
        "document_recall_at_8": round(doc_recall, 4),
        "ranked_chunk_ids": hit_ids,
        "ranked_document_ids": doc_ids,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=V2_DIR / "dataset" / "dataset_v2.jsonl")
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--limit", type=int, default=None, help="smoke: first N queries")
    parser.add_argument("--k", type=int, default=K)
    parser.add_argument("--outdir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args()

    dataset_digest = None if args.skip_verify else verify_dataset(args.dataset)
    records = load_dataset(args.dataset)
    if args.limit:
        records = records[: args.limit]

    tenant = cv.load_tenant()
    user_id = tenant["user_id"]
    kb_id = tenant["knowledge_base_id"]
    frozen = cv.load_frozen()

    embed_cache = EmbeddingCache(args.outdir / "query_embeddings_cache.json")
    repository = MemoRepository(SQLAlchemyChunkRepository())
    corpus = repository.list_chunks(user_id=user_id, knowledge_base_id=kb_id)
    if len(corpus) != frozen["total_pg_chunks"]:
        print(f"[fatal] corpus changed: {len(corpus)} != frozen {frozen['total_pg_chunks']}", flush=True)
        return 2

    retriever_plain = LocalRAGRetriever(repository=repository, embedder=embed_cache)
    config = retriever_plain.config
    config_snapshot = dataclasses.asdict(config)
    rgt = reranker_v2.V2Reranker(model="gte-rerank-v2")
    rqw = reranker_v2.V2Reranker(model="qwen3-rerank")
    retriever_gte = LocalRAGRetriever(repository=repository, embedder=embed_cache, reranker=rgt)
    retriever_qwen = LocalRAGRetriever(repository=repository, embedder=embed_cache, reranker=rqw)
    retrievers = {
        "dense_only": retriever_plain,
        "bm25_only": retriever_plain,
        "hybrid": retriever_plain,
        "hybrid_gte_rerank_v2": retriever_gte,
        "hybrid_qwen3_rerank": retriever_qwen,
    }
    reranker_models = {
        "hybrid_gte_rerank_v2": "gte-rerank-v2",
        "hybrid_qwen3_rerank": "qwen3-rerank",
    }

    counters = {
        "embedding_calls_total": 0,
        "rerank_calls_total": 0,
        "api_failures_total": 0,
        "rerank_fallback_queries_total": 0,
        "errors_total": 0,
    }

    for mode in args.modes:
        retriever = retrievers[mode]
        per_query = []
        print(f"[mode] {mode} ({len(records)} queries, k={args.k})", flush=True)
        for index, record in enumerate(records, 1):
            query = record["query"]
            started = time.perf_counter()
            observation = {}
            try:
                if mode == "dense_only":
                    results = retriever.retrieve_dense_only(
                        query, user_id=user_id, knowledge_base_id=kb_id, final_top_k=args.k)
                elif mode == "bm25_only":
                    bm25_started = time.perf_counter()
                    lexical, bm25_latency = retriever._bm25(
                        query, user_id=user_id, knowledge_base_id=kb_id)
                    results = retriever._select_diverse(lexical, args.k)
                    observation = {
                        "bm25_candidate_count": len(lexical),
                        "bm25_latency": round(bm25_latency, 6),
                        "total_retrieval_latency": round(time.perf_counter() - bm25_started, 6),
                    }
                elif mode == "hybrid":
                    results = retriever.retrieve_hybrid(
                        query, user_id=user_id, knowledge_base_id=kb_id,
                        apply_rerank=False, final_top_k=args.k)
                else:
                    results = retriever.retrieve_hybrid(
                        query, user_id=user_id, knowledge_base_id=kb_id,
                        apply_rerank=True, final_top_k=args.k)
            except Exception as exc:
                results = []
                observation["error"] = f"{type(exc).__name__}: {exc}"
                counters["errors_total"] += 1
                print(f"[error] {mode} {record['sample_id']}: {exc}", flush=True)
            total_latency = time.perf_counter() - started
            observation.update({k2: v for k2, v in (retriever.last_observation or {}).items()
                                if k2 not in observation})
            observation.setdefault("total_retrieval_latency", round(total_latency, 6))

            rerank_fell_back = bool(observation.get("rerank_fallback_used"))
            if rerank_fell_back:
                counters["rerank_fallback_queries_total"] += 1
            if mode in reranker_models:
                if rerank_fell_back:
                    counters["api_failures_total"] += 1

            metrics = per_query_metrics(record, results, args.k)
            per_query.append({
                "sample_id": record["sample_id"],
                "query": query,
                "query_type": record["query_type"],
                "domain": record["domain"],
                "gold_document_id": record["gold_document_id"],
                "gold_chunk_ids": record["gold_chunk_ids"],
                "rerank_fell_back": rerank_fell_back,
                "rerank_model": reranker_models.get(mode),
                "observation": observation,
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
                **metrics,
            })
            if index % 25 == 0 or index == len(records):
                print(f"  [{mode}] {index}/{len(records)}", flush=True)

        latency_list = [pq["observation"].get("total_retrieval_latency", 0.0) for pq in per_query]
        latency_list = [v for v in latency_list if v is not None]
        def pct(p):
            return round(sorted(latency_list)[min(len(latency_list) - 1, int(p / 100 * len(latency_list)))], 4) if latency_list else None
        rerank_errors = [pq["sample_id"] for pq in per_query if pq["rerank_fell_back"]]

        payload = {
            "mode": mode,
            "k": args.k,
            "environment": {
                "dataset_sha256": dataset_digest,
                "dataset_samples": len(records),
                "kb_fingerprint": frozen["fingerprint_sha256_pg_chunks"],
                "tenant": {"user_id": user_id, "knowledge_base_id": kb_id},
                "config": config_snapshot,
                "reranker_model": reranker_models.get(mode),
                "corpus": {"chunks": len(corpus),
                           "documents": len({c["document_id"] for c in corpus})},
            },
            "counters": {
                "embedding_cache_hits": embed_cache.hits,
                "embedding_cache_misses": embed_cache.misses,
                "embedding_calls_total": embed_cache.hits + embed_cache.misses,
                "rerank_calls": rgt.calls + rqw.calls,
                "rerank_failures": rgt.failures + rqw.failures,
                "rerank_fallback_queries": len(rerank_errors),
                "api_failures": counters["api_failures_total"],
                "errors": counters["errors_total"],
            },
            "latency": {
                "mean": round(statistics.mean(latency_list), 4) if latency_list else None,
                "p50": pct(50),
                "p95": pct(95),
                "max": round(max(latency_list), 4) if latency_list else None,
            },
            "rerank_error_queries": rerank_errors,
            "per_query": per_query,
        }
        args.outdir.mkdir(parents=True, exist_ok=True)
        (args.outdir / f"{mode}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[wrote] {args.outdir / (mode + '.json')}", flush=True)

    embed_cache.persist()
    print(f"[counters] embedding_calls={embed_cache.hits + embed_cache.misses} "
          f"(hits={embed_cache.hits}, misses={embed_cache.misses}) "
          f"rerank_calls={rgt.calls + rqw.calls} failures={rgt.failures + rqw.failures} "
          f"fallback_queries={counters['rerank_fallback_queries_total']} errors={counters['errors_total']}",
          flush=True)
    return 0


if __name__ == "__main__":
    main()
