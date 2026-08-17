"""Deterministic audit of Benchmark V2 candidate dataset -> frozen dataset.

Implements the 11 frozen audit checks:

 1. query exact duplicate
 2. query near-duplicate (char 2-gram Jaccard >= 0.75)
 3. query-gold lexical overlap too high (BM25 token overlap / LCS)
 4. query leaks the answer (shared numeric tokens)
 5. gold cannot answer standalone (or with allowed neighbour context)
 6. year / entity ambiguity (bare year shared by many documents, no anchor)
 7. gold is a garbage chunk (TOC / header / footer / reference / contact)
 8. query too simple (too short / generic)
 9. equivalent gold chunks exist elsewhere (same-domain token similarity)
10. numeric/table query semantics mismatch the gold (numeric/table heuristics)
11. hard-negative query has no unique semantic target (no confuser found)

The audit NEVER uses retrieval results. Failing candidates are excluded with
their reasons; the surviving candidates are trimmed deterministically to the
frozen target matrix (per domain x query_type) and frozen:

  dataset/dataset_v2.jsonl
  dataset/dataset_meta.json
  dataset/dataset.sha256
  dataset/dataset_audit_report.md

Run:
    /home/xie/miniconda3/envs/deepresearch311/bin/python \
        benchmarks/rag_retrieval_v2/scripts/audit_dataset_v2.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common_v2 as cv  # noqa: E402

# Frozen final target matrix (domain rows x query_type columns, sum 250).
TARGETS: dict[str, dict[str, int]] = {
    "ai_digital":             {"semantic_paraphrase": 15, "keyword_entity": 12, "numeric_factual": 15,
                               "table_clause": 10, "context_dependent": 9, "hard_negative": 14},
    "energy":                 {"semantic_paraphrase": 12, "keyword_entity": 10, "numeric_factual": 12,
                               "table_clause": 8, "context_dependent": 7, "hard_negative": 11},
    "manufacturing":          {"semantic_paraphrase": 4, "keyword_entity": 3, "numeric_factual": 4,
                               "table_clause": 3, "context_dependent": 2, "hard_negative": 4},
    "automotive_mobility":    {"semantic_paraphrase": 4, "keyword_entity": 4, "numeric_factual": 4,
                               "table_clause": 3, "context_dependent": 2, "hard_negative": 1},
    "medical_health":         {"semantic_paraphrase": 3, "keyword_entity": 3, "numeric_factual": 3,
                               "table_clause": 3, "context_dependent": 2, "hard_negative": 1},
    "frontier_digital_economy": {"semantic_paraphrase": 12, "keyword_entity": 8, "numeric_factual": 12,
                                 "table_clause": 8, "context_dependent": 8, "hard_negative": 14},
}


def check_year_ambiguity(query: str, corpus_chunks: list[dict]) -> list[str]:
    """A bare year shared by many documents is ambiguous only when the query
    carries no other anchor (years + stopwords removed)."""
    years = set(re.findall(r"(?:19|20)\d{2}", query))
    issues = []
    for year in years:
        docs_with_year = {
            chunk["document_id"]
            for chunk in corpus_chunks
            if year in chunk["original_content"]
        }
        if len(docs_with_year) > cv.AUDIT_THRESHOLDS["year_ambiguity_docs"] \
                and cv.meaningful_anchor_length(query) < 6:
            issues.append(f"年份 {year} 出现在 {len(docs_with_year)} 个文档中且 query 缺乏其他锚点（歧义）")
    return issues


def build_signature_index(corpus: list[dict]) -> dict[str, list[dict]]:
    by_domain = cv.domain_chunk_index(corpus)
    index = {}
    for domain, chunks in by_domain.items():
        entries = []
        for chunk in chunks:
            entries.append({
                "chunk_id": chunk["chunk_id"],
                "document_id": chunk["document_id"],
                "sig": cv.chunk_signature(chunk["original_content"]),
            })
        index[domain] = entries
    return index


def check_equivalent_golds(record: dict, signature_index: dict) -> list[str]:
    """Text-level near-duplicates via minhash char-3gram similarity:
    cross-document >= 0.5, same-document >= 0.6."""
    gold = record["gold_chunk_ids"][0]
    gold_doc = record["gold_document_id"]
    gold_sig = cv.chunk_signature(record["source_text"])
    cross_threshold = 0.5
    same_threshold = 0.6
    cross = 0
    same = 0
    for entry in signature_index.get(record["domain"], []):
        if entry["chunk_id"] == gold:
            continue
        sim = cv.sig_jaccard(gold_sig, entry["sig"])
        if entry["document_id"] == gold_doc:
            if sim >= same_threshold:
                same += 1
        elif sim >= cross_threshold:
            cross += 1
            if cross >= 3:
                break
    issues = []
    if cross:
        issues.append(f"存在 {cross} 个他文档文本近重复 chunk（minhash≥{cross_threshold}）")
    if same >= 2:
        issues.append(f"同文档存在 {same} 个文本近重复 chunk（minhash≥{same_threshold}）")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path,
                        default=Path(__file__).resolve().parents[1] / "dataset" / "candidate_dataset.jsonl")
    parser.add_argument("--limit", type=int, default=None, help="audit only first N candidates (smoke)")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    records = [json.loads(line) for line in args.candidates.read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        records = records[: args.limit]
    corpus = cv.load_corpus()
    corpus_by_id = cv.corpus_by_id(corpus)
    signature_index = build_signature_index(corpus)
    print(f"[audit] {len(records)} candidates, {len(corpus)} corpus chunks", flush=True)

    # ---- pass 1: per-sample deterministic checks ----
    issues_by_sample: dict[str, list[str]] = {}
    near_dup_pairs = []
    for index, rec in enumerate(records):
        issues: list[str] = []
        chunk = corpus_by_id[rec["gold_chunk_ids"][0]]
        neighbors = [corpus_by_id[cid] for cid in rec.get("neighbor_chunk_ids", []) if cid in corpus_by_id]

        # 1+2: duplicates (exact + near)
        for other in records[:index]:
            if other["query"] == rec["query"]:
                issues.append("query 与 %s 完全重复" % other["sample_id"])
                break
        for other in records[:index]:
            j = cv.jaccard(cv.char_ngrams(rec["query"]), cv.char_ngrams(other["query"]))
            if j >= cv.AUDIT_THRESHOLDS["near_dup_reject"]:
                near_dup_pairs.append((rec["sample_id"], other["sample_id"], round(j, 3)))
                issues.append(f"query 与 {other['sample_id']} 近重复 (J={j:.2f})")
                break

        # 3+4: overlap / leakage (re-run independently of build)
        gate_issues, audit = cv.audit_query(rec["query"], chunk, rec["query_type"], neighbors)
        issues.extend(gate_issues)
        rec["audit"] = audit

        # 6: year ambiguity (skipped for hard_negative: uniqueness enforced via confusers)
        if rec["query_type"] != "hard_negative":
            issues.extend(check_year_ambiguity(rec["query"], corpus))

        # 7: gold garbage
        garbage, reason = cv.classify_garbage(chunk)
        if garbage:
            issues.append(f"gold 为疑似垃圾 chunk（{reason}）")

        # 8: too simple
        if len(rec["query"]) < cv.AUDIT_THRESHOLDS["simple_len"]:
            issues.append("query 过短")
        elif cv.meaningful_anchor_length(rec["query"]) < 2:
            issues.append("query 过简（仅有泛指词）")

        # 9: equivalent golds
        if rec["query_type"] != "hard_negative":
            issues.extend(check_equivalent_golds(rec, signature_index))

        # 10: numeric/table semantic validity
        if rec["query_type"] == "numeric_factual":
            nums = cv.numeric_tokens(chunk["original_content"])
            if not nums:
                issues.append("numeric query 的 gold 无任何数值")
        if rec["query_type"] == "table_clause":
            if not (cv.is_table(chunk["original_content"]) or cv.clause_signal(chunk["original_content"])):
                issues.append("table_clause query 的 gold 非表格/条款")

        # 11: hard-negative uniqueness
        if rec["query_type"] == "hard_negative":
            confusers = rec.get("hard_negative_confusers") or []
            if not confusers:
                issues.append("hard-negative 无干扰候选（语义目标不唯一或干扰不足）")

        issues_by_sample[rec["sample_id"]] = list(dict.fromkeys(issues))

    # ---- pass 2: balance to frozen targets, deterministic ----
    passed = [rec for rec in records if not issues_by_sample[rec["sample_id"]]]
    failed = [rec for rec in records if issues_by_sample[rec["sample_id"]]]

    chosen: list[dict] = []
    chosen_ids = set()
    shortfalls = []
    for domain in TARGETS:
        for qtype in cv.QUERY_TYPES:
            target = TARGETS[domain][qtype]
            cell = [rec for rec in passed
                    if rec["domain"] == domain and rec["query_type"] == qtype]
            keep = cell[:target]
            chosen.extend(keep)
            chosen_ids.update(rec["sample_id"] for rec in keep)
            if len(keep) < target:
                shortfalls.append(f"{domain}/{qtype}: {len(keep)}/{target}")
    dropped_for_balance = [rec["sample_id"] for rec in passed if rec["sample_id"] not in chosen_ids]

    chosen.sort(key=lambda rec: rec["sample_id"])
    for index, rec in enumerate(chosen, 1):
        rec["sample_id"] = f"bench-v2-{index:04d}"

    digest, lines = cv.sha256_of_records(chosen)
    out_dir = Path(__file__).resolve().parents[1] / "dataset"
    out_file = args.out or (out_dir / "dataset_v2.jsonl")
    out_file.write_text(lines, encoding="utf-8")
    (out_file.with_suffix(out_file.suffix + ".sha256")).write_text(
        f"{digest}  {out_file.name}\n", encoding="utf-8"
    )

    doc_names = {chunk["document_id"]: chunk["filename"] for chunk in corpus}
    meta = {
        "dataset": "Benchmark V2 frozen Query-Gold",
        "candidate_count": len(records),
        "frozen_count": len(chosen),
        "by_domain": dict(Counter(rec["domain"] for rec in chosen)),
        "by_type": dict(Counter(rec["query_type"] for rec in chosen)),
        "by_domain_type": {
            d: {t: sum(1 for r in chosen if r["domain"] == d and r["query_type"] == t)
                for t in cv.QUERY_TYPES}
            for d in TARGETS
        },
        "sha256": digest,
        "audit": {
            "passed": len(passed),
            "failed": len(failed),
            "dropped_for_balance": len(dropped_for_balance),
            "shortfalls": shortfalls,
            "near_dup_pairs": near_dup_pairs,
        },
        "frozen_kb_fingerprint": cv.load_frozen()["fingerprint_sha256_pg_chunks"],
        "tenant": cv.load_tenant(),
        "documents": doc_names,
    }
    (out_dir / "dataset_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8")

    # ---- audit report ----
    report = [
        "# Benchmark V2 Dataset Audit Report",
        "",
        f"- candidates: {len(records)}",
        f"- frozen: {len(chosen)}",
        f"- failed by audit: {len(failed)}",
        f"- dropped for balance: {len(dropped_for_balance)}",
        f"- per type: {json.dumps(meta['by_type'], ensure_ascii=False)}",
        f"- per domain: {json.dumps(meta['by_domain'], ensure_ascii=False)}",
        f"- shortfalls: {shortfalls or '无'}",
        f"- sha256: `{digest}`",
        "",
        "## Frozen samples",
        "",
        "| sample_id | type | domain | doc | overlap | lcs | shared_numerics | query |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for rec in chosen:
        a = rec["audit"]
        report.append(
            f"| {rec['sample_id']} | {rec['query_type']} | {rec['domain']} | {rec['gold_document']} "
            f"| {a['overlap_ratio']} | {a['lcs']} | {','.join(a['shared_numerics']) or '-'} | {rec['query']} |"
        )
    report += ["", "## Failed candidates (reasons)", ""]
    for rec in failed:
        report.append(f"- {rec['sample_id']} [{rec['domain']}/{rec['query_type']}] "
                      f"{rec['gold_document']}: {'；'.join(issues_by_sample[rec['sample_id']])}"
                      + (f" — q: {rec['query']}" if rec.get("query") else ""))
    report += [
        "",
        "## Notes",
        "",
        "- All checks are deterministic; no retrieval result was used at any stage.",
        "- `source_text` is stored for audit only and never participates in retrieval.",
        "- Frozen dataset hash is enforced by run_benchmark_v2.py before any experiment.",
        "- LLM inputs were limited to title + gold chunk + neighbour chunks + metadata.",
    ]
    (out_dir / "dataset_audit_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")

    print(f"[frozen] {out_file}: {len(chosen)} samples, sha256={digest[:16]}...", flush=True)
    print(f"[meta] {out_dir / 'dataset_meta.json'}", flush=True)
    print(f"[audit] {out_dir / 'dataset_audit_report.md'}", flush=True)
    return 0


if __name__ == "__main__":
    main()
