"""Benchmark V2 — metrics aggregation, grouped analysis, paired bootstrap,
failure-case extraction.

Consumes results/<mode>.json from run_benchmark_v2.py and writes:
  results/summary.json           overall comparison
  results/grouped_metrics.json   by query type and by domain
  results/bootstrap_results.json paired bootstrap (5000 resamples, 95% CI)
  results/failure_cases.json     case-level error analysis

Reranker-arm queries that fell back (rerank_fell_back=True) are EXCLUDED from
that arm's aggregates and reported separately; paired comparisons use the
intersection of valid queries.
"""

from __future__ import annotations

import json
import math
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

V2_DIR = Path(__file__).resolve().parents[1]
RESULTS_DIR = V2_DIR / "results"

MODES = ("dense_only", "bm25_only", "hybrid", "hybrid_gte_rerank_v2", "hybrid_qwen3_rerank")
BOOTSTRAP_R = 5000
SEED = 20260817


def load_mode(mode: str) -> dict:
    path = RESULTS_DIR / f"{mode}.json"
    if not path.exists():
        return {"mode": mode, "error": f"missing {path.name}"}
    return json.loads(path.read_text(encoding="utf-8"))


def valid_queries(payload: dict) -> list[dict]:
    """Queries with genuine results for this mode (fallbacks excluded for rerank arms)."""
    out = []
    for pq in payload.get("per_query", []):
        if payload.get("mode", "").startswith("hybrid_") and "rerank" in payload.get("mode", ""):
            if pq.get("rerank_fell_back"):
                continue
        out.append(pq)
    return out


def aggregate(queries: list[dict]) -> dict:
    n = len(queries)
    if not n:
        return {"queries": 0}
    mean = lambda key: round(sum(q[key] for q in queries) / n, 4)
    return {
        "queries": n,
        "recall_at_1": mean("recall_at_1"),
        "recall_at_3": mean("recall_at_3"),
        "recall_at_8": mean("recall_at_8"),
        "mrr": mean("mrr"),
        "ndcg_at_8": mean("ndcg_at_8"),
        "document_recall_at_8": mean("document_recall_at_8"),
        "successful_queries": sum(1 for q in queries if q["hit"]),
        "failed_queries": sum(1 for q in queries if not q["hit"]),
    }


def paired_bootstrap(a_queries: dict[str, dict], b_queries: dict[str, dict], rng: random.Random):
    common = sorted(set(a_queries) & set(b_queries))
    n = len(common)
    if n < 2:
        return {"queries": n, "error": "too few paired queries"}
    def delta(metric):
        a = [a_queries[sid][metric] for sid in common]
        b = [b_queries[sid][metric] for sid in common]
        diffs = [b[i] - a[i] for i in range(n)]
        samples = []
        for _ in range(BOOTSTRAP_R):
            sample = [diffs[rng.randrange(n)] for _ in range(n)]
            samples.append(sum(sample) / n)
        samples.sort()
        return {
            "mean_delta": round(sum(diffs) / n, 4),
            "ci95": [round(samples[int(0.025 * BOOTSTRAP_R)], 4),
                     round(samples[int(0.975 * BOOTSTRAP_R)], 4)],
            "crosses_zero": samples[int(0.025 * BOOTSTRAP_R)] <= 0 <= samples[int(0.975 * BOOTSTRAP_R)],
        }
    return {
        "paired_queries": n,
        "resamples": BOOTSTRAP_R,
        "recall_at_8_delta": delta("recall_at_8"),
        "mrr_delta": delta("mrr"),
    }


def main() -> int:
    payloads = {mode: load_mode(mode) for mode in MODES}
    valid = {mode: {pq["sample_id"]: pq for pq in valid_queries(payloads[mode])}
             for mode in MODES if "per_query" in payloads[mode]}

    overall = {mode: aggregate(list(valid[mode].values())) for mode in MODES if mode in valid}
    summary = {
        "k": payloads["hybrid"].get("k", 8),
        "dataset_sha256": payloads["hybrid"].get("environment", {}).get("dataset_sha256"),
        "kb_fingerprint": payloads["hybrid"].get("environment", {}).get("kb_fingerprint"),
        "overall": overall,
        "rerank_fallback_exclusions": {
            mode: payloads[mode].get("rerank_error_queries", [])
            for mode in ("hybrid_gte_rerank_v2", "hybrid_qwen3_rerank")
            if mode in payloads
        },
    }

    # grouped
    grouped = {"by_query_type": {}, "by_domain": {}}
    all_types = sorted({pq["query_type"] for m in valid.values() for pq in m.values()})
    all_domains = sorted({pq["domain"] for m in valid.values() for pq in m.values()})
    for t in all_types:
        grouped["by_query_type"][t] = {
            mode: aggregate([pq for pq in valid[mode].values() if pq["query_type"] == t])
            for mode in MODES if mode in valid
        }
    for d in all_domains:
        grouped["by_domain"][d] = {
            mode: aggregate([pq for pq in valid[mode].values() if pq["domain"] == d])
            for mode in MODES if mode in valid
        }

    # bootstrap: primary C vs A; secondary D vs C, E vs C, B vs A
    rng = random.Random(SEED)
    bootstrap = {
        "hybrid_minus_dense_only": paired_bootstrap(valid["dense_only"], valid["hybrid"], rng),
        "hybrid_minus_bm25_only": paired_bootstrap(valid["bm25_only"], valid["hybrid"], rng),
    }
    for rerank_mode in ("hybrid_gte_rerank_v2", "hybrid_qwen3_rerank"):
        if rerank_mode in valid:
            bootstrap[f"{rerank_mode}_minus_hybrid"] = paired_bootstrap(
                valid["hybrid"], valid[rerank_mode], rng)

    # failure cases
    cases: dict[str, list[dict]] = {}
    def snapshot(sid, mode):
        pq = valid[mode][sid]
        return {
            "sample_id": sid, "query": pq["query"], "query_type": pq["query_type"],
            "domain": pq["domain"], "gold_document": pq.get("gold_document_id"),
            "gold_chunk_ids": pq["gold_chunk_ids"],
            "gold_rank": pq["first_gold_rank"],
            "recall_at_8": pq["recall_at_8"], "mrr": pq["mrr"],
        }

    # 1. Dense -> Hybrid largest improvement
    common_dh = sorted(set(valid["dense_only"]) & set(valid["hybrid"]))
    gains = []
    for sid in common_dh:
        d, h = valid["dense_only"][sid], valid["hybrid"][sid]
        gains.append((h["recall_at_8"] - d["recall_at_8"], h["mrr"] - d["mrr"], sid))
    gains.sort(key=lambda t: (t[0], t[1]), reverse=True)
    cases["dense_to_hybrid_biggest_improvements"] = [
        {**snapshot(sid, "hybrid"),
         "dense_recall_at_8": valid["dense_only"][sid]["recall_at_8"],
         "dense_mrr": valid["dense_only"][sid]["mrr"],
         "dense_gold_rank": valid["dense_only"][sid]["first_gold_rank"]}
        for _, _, sid in gains[:8]
    ]
    # 2. Dense correct but Hybrid degraded
    cases["dense_ok_hybrid_degraded"] = [
        snapshot(sid, "hybrid") for sid in common_dh
        if valid["dense_only"][sid]["hit"] and not valid["hybrid"][sid]["hit"]
    ]
    # 3. Hybrid -> Reranker largest improvement (gte)
    for rerank_mode in ("hybrid_gte_rerank_v2", "hybrid_qwen3_rerank"):
        if rerank_mode not in valid:
            continue
        common = sorted(set(valid["hybrid"]) & set(valid[rerank_mode]))
        imp = []
        for sid in common:
            h, r = valid["hybrid"][sid], valid[rerank_mode][sid]
            imp.append((r["mrr"] - h["mrr"], r["recall_at_8"] - h["recall_at_8"], sid))
        imp.sort(key=lambda t: (t[0], t[1]), reverse=True)
        cases[f"hybrid_to_{rerank_mode}_biggest_improvements"] = [
            {**snapshot(sid, rerank_mode),
             "hybrid_mrr": valid["hybrid"][sid]["mrr"],
             "hybrid_gold_rank": valid["hybrid"][sid]["first_gold_rank"]}
            for _, _, sid in imp[:6]
        ]
        # 4. Reranker pushed gold out of top-k
        cases[f"{rerank_mode}_gold_pushed_out"] = [
            snapshot(sid, rerank_mode) for sid in common
            if valid["hybrid"][sid]["hit"] and not valid[rerank_mode][sid]["hit"]
        ]
    # 5. all recall@8 misses per mode
    cases["recall8_misses"] = {
        mode: [snapshot(sid, mode) for sid, pq in valid[mode].items() if not pq["hit"]]
        for mode in MODES if mode in valid
    }
    # 6. hard-negative failures
    cases["hard_negative_failures"] = [
        snapshot(sid, "hybrid") for sid, pq in valid["hybrid"].items()
        if pq["query_type"] == "hard_negative" and not pq["hit"]
    ]
    # 7. numeric/table failures
    cases["numeric_table_failures"] = [
        snapshot(sid, "hybrid") for sid, pq in valid["hybrid"].items()
        if pq["query_type"] in ("numeric_factual", "table_clause") and not pq["hit"]
    ]

    # engineering counters
    engineering = {}
    for mode in MODES:
        if mode not in payloads or "counters" not in payloads[mode]:
            continue
        engineering[mode] = {
            **payloads[mode]["counters"],
            "latency": payloads[mode]["latency"],
        }

    outputs = {
        "summary.json": summary,
        "grouped_metrics.json": grouped,
        "bootstrap_results.json": bootstrap,
        "failure_cases.json": cases,
        "engineering_metrics.json": engineering,
    }
    for name, data in outputs.items():
        (RESULTS_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
        print(f"[wrote] {RESULTS_DIR / name}", flush=True)

    print("\n===== OVERALL =====", flush=True)
    for mode in MODES:
        if mode not in overall:
            continue
        o = overall[mode]
        print(f"{mode:26s} R@1={o['recall_at_1']:.3f} R@3={o['recall_at_3']:.3f} "
              f"R@8={o['recall_at_8']:.3f} MRR={o['mrr']:.3f} nDCG@8={o['ndcg_at_8']:.3f} "
              f"DocR@8={o['document_recall_at_8']:.3f} succ={o['successful_queries']}/{o['queries']}",
              flush=True)
    print("\n===== PRIMARY C vs A (Hybrid - Dense-only) =====", flush=True)
    b = bootstrap["hybrid_minus_dense_only"]
    for metric in ("recall_at_8_delta", "mrr_delta"):
        d = b[metric]
        print(f"  {metric}: mean={d['mean_delta']} 95%CI={d['ci95']} crosses_zero={d['crosses_zero']}",
              flush=True)
    return 0


if __name__ == "__main__":
    main()
