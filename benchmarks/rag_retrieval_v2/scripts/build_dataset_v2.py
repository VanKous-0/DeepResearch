"""Build Benchmark V2 candidate Query-Gold dataset (~330-350 candidates).

Sampling is stratified by (domain, query_type) with FIXED target counts, NOT
proportional to chunk counts (the AI bucket has ~57% of chunks but only ~30%
of the dataset). Chunk reuse across samples is forbidden; per-document caps
keep single giant reports from dominating.

LLM input is strictly limited to: document title, the gold chunk, the previous
and next neighbour chunks when relevant, and metadata (domain, page, section).
The full document is never passed. Generation constraints and the deterministic
gates follow the frozen rules (see common_v2.audit_query).

Output: benchmarks/rag_retrieval_v2/dataset/candidate_dataset.jsonl
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import common_v2 as cv  # noqa: E402

OUT_DIR = cv.V2_DIR / "dataset"

# Frozen target matrix: domain rows x query-type columns (sums to 250).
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
CANDIDATE_MULTIPLIER = 1.35  # generate ~1.35x targets; audit drops to target

TYPE_PROMPTS = {
    "semantic_paraphrase": (
        "语义改写类问题。先概括片段主旨，再用完全不同的措辞/近义表达提问（例如“市场规模”说成“体量”）。"
        "不得连续照抄原文超过 6 个字，不得重复原文整句结构。"
    ),
    "keyword_entity": (
        "关键词/实体类问题。必须包含片段中的某个精确专名/代码（公司、机构、型号、术语、证券代码等），"
        "专名一字不差，其余部分用自己的话改写。围绕该实体的某属性提问。"
    ),
    "numeric_factual": (
        "数值/事实类问题。针对片段中的年份、比例、规模、成本、指标等提问，"
        "问题中绝对不得出现答案数值本身，否则视为泄漏。"
    ),
    "table_clause": (
        "表格/条款类问题。针对片段中的表格统计项、政策条款、标准定义等提问，"
        "问题用自然语言描述要查的表格项/条款内容，不得照抄表格原文。"
    ),
    "context_dependent": (
        "上下文依赖类问题。使用指代词（“该板块”“上述公司”“其业绩”等）且不点明具体对象，"
        "读者需结合片段前文才能理解；问题应能被该片段结合前文回答。"
    ),
    "hard_negative": (
        "hard-negative 类问题。知识库中存在多份高度相似的文档（如不同年份的同类报告、中国 vs 全球、"
        "相似指标/实体/年份），问题必须给出明确唯一的语义目标（如特定年份、特定主体、特定口径），"
        "答案唯一指向当前片段，但语料中存在字面相似的干扰候选。问题本身不得含糊或歧义。"
    ),
}

SYSTEM_PROMPT = (
    "你是检索评测数据集构造助手。把给定知识库片段改写成一条自然的中文检索查询。"
    "输出 JSON：{\"query\": \"...\"}。query 8~60 字，模拟真实用户提问；"
    "绝不包含答案本身（数字/日期/结论）；绝不照抄原文连续片段。"
)


def doc_caps(domain: str, n_docs: int) -> int:
    """Per-document sample caps: keep big reports from dominating small domains."""
    if domain in ("ai_digital", "energy", "frontier_digital_economy"):
        return 16
    return 12


def pick_chunks(pool: list[dict], wanted: int, rng: random.Random,
                used_ids: set[str], cap: int) -> list[dict]:
    candidates = [c for c in pool if c["chunk_id"] not in used_ids]
    by_doc: dict[str, list[dict]] = defaultdict(list)
    for c in candidates:
        by_doc[c["document_id"]].append(c)
    for doc in by_doc:
        rng.shuffle(by_doc[doc])
    chosen: list[dict] = []
    docs = sorted(by_doc)
    rng.shuffle(docs)
    while len(chosen) < wanted and docs:
        progressed = False
        for doc in list(docs):
            if len(chosen) >= wanted:
                break
            if by_doc[doc]:
                chosen.append(by_doc[doc].pop(0))
                used_ids.add(chosen[-1]["chunk_id"])
                progressed = True
            if by_doc[doc] and sum(1 for c in chosen if c["document_id"] == doc) >= cap:
                docs.remove(doc)
        if not progressed:
            break
    return chosen


def generation_context(chunk: dict, corpus_by_id: dict[str, dict]) -> tuple[str, list[dict]]:
    """Build the allowed LLM context: gold + previous/next neighbours only."""
    neighbors: list[dict] = []
    parts = [
        f"文档标题：{chunk['filename']}",
        f"领域：{cv.classify_domain(chunk['filename'])}",
        f"章节路径：{' > '.join(chunk.get('section_path') or []) or '（无）'}",
    ]
    prev_id = chunk.get("previous_chunk_id")
    next_id = chunk.get("next_chunk_id")
    if prev_id and prev_id in corpus_by_id:
        prev = corpus_by_id[prev_id]
        if prev["document_id"] == chunk["document_id"]:
            neighbors.append(prev)
            parts.append(f"前文邻接片段（参考用）：\n{prev['original_content']}")
    if next_id and next_id in corpus_by_id:
        nxt = corpus_by_id[next_id]
        if nxt["document_id"] == chunk["document_id"]:
            neighbors.append(nxt)
            parts.append(f"后文邻接片段（参考用）：\n{nxt['original_content']}")
    parts.append(f"目标片段内容：\n{chunk['original_content']}")
    return "\n\n".join(parts), neighbors


def generate_query(client, model: str, chunk: dict, qtype: str,
                   context: str, feedback: str | None = None, temperature: float = 0.7):
    instruction = TYPE_PROMPTS[qtype]
    user = f"{context}\n\n问题类型要求：{instruction}"
    if feedback:
        user += f"\n上一版问题被审计拒绝，原因：{feedback}。请按原因修改后重新输出。"
    kwargs = dict(
        model=model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": user}],
        temperature=temperature,
    )
    for attempt in range(2):
        try:
            if attempt == 0:
                kwargs["response_format"] = {"type": "json_object"}
            else:
                kwargs.pop("response_format", None)
            response = client.chat.completions.create(**kwargs)
            text = (response.choices[0].message.content or "").strip()
            text = re.sub(r"^```(?:json)?|```$", "", text).strip()
            data = json.loads(text)
            query = str(data.get("query", "")).strip()
            if query:
                return query, None
            raise ValueError("empty query")
        except Exception as exc:
            last = f"{type(exc).__name__}: {exc}"
    return "", last


def find_confusers(query: str, gold_chunk: dict, corpus: list[dict],
                   corpus_by_id: dict[str, dict]) -> list[dict]:
    """Chunks in OTHER documents sharing strong lexical anchors with the query."""
    query_tokens = set(cv.tokenize(query))
    query_years = set(re.findall(r"(?:19|20)\d{2}", query))
    confusers = []
    for chunk in corpus:
        if chunk["document_id"] == gold_chunk["document_id"]:
            continue
        tokens = set(cv.tokenize(chunk["original_content"]))
        overlap = len(query_tokens & tokens)
        years = set(re.findall(r"(?:19|20)\d{2}", chunk["original_content"]))
        if overlap >= 4 or (query_years and years & query_years and overlap >= 2):
            confusers.append(chunk)
    return confusers[:20]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=__import__("os").getenv("OPENAI_MODEL", "qwen3-max"))
    parser.add_argument("--seed", type=int, default=20260817)
    parser.add_argument("--multiplier", type=float, default=CANDIDATE_MULTIPLIER)
    parser.add_argument("--max-regenerate-rounds", type=int, default=2)
    parser.add_argument("--out", type=Path, default=OUT_DIR / "candidate_dataset.jsonl")
    parser.add_argument("--exclude-chunk-ids", default=None,
                        help="comma-separated chunk ids to exclude (audit-regenerated chunks)")
    parser.add_argument("--no-llm", action="store_true", help="sampling dry-run only")
    args = parser.parse_args()

    corpus = cv.load_corpus()
    corpus_by_id = cv.corpus_by_id(corpus)
    print(f"[corpus] {len(corpus)} chunks / {len({c['document_id'] for c in corpus})} docs", flush=True)

    pool_counts = cv.type_pool_counts(corpus)
    print("[pools] (domain x type):", flush=True)
    for domain, counts in sorted(pool_counts.items()):
        print(f"  {domain}: {counts}", flush=True)

    rng = random.Random(args.seed)
    used_ids: set[str] = set()
    if args.exclude_chunk_ids:
        excluded_ids = {value.strip() for value in args.exclude_chunk_ids.split(",") if value.strip()}
        known = {c["chunk_id"] for c in corpus}
        used_ids.update(cid for cid in excluded_ids if cid in known)
        print(f"[exclude] {len(used_ids)} chunks excluded by denylist", flush=True)
    client = cv.make_llm_client()
    records: list[dict] = []
    excluded: list[dict] = []
    accepted_queries: list[str] = []
    sample_no = 0

    domains = [d for d in TARGETS]
    for domain in domains:
        domain_chunks = [c for c in corpus if cv.classify_domain(c["filename"]) == domain]
        for qtype in cv.QUERY_TYPES:
            target = TARGETS[domain][qtype]
            wanted = max(1, int(round(target * args.multiplier)))
            pool = [c for c in domain_chunks if cv.build_pool(c, qtype)]
            cap = doc_caps(domain, len({c["document_id"] for c in domain_chunks}))
            chosen = pick_chunks(pool, wanted, rng, used_ids, cap)
            print(f"[plan] {domain}/{qtype}: pool={len(pool)} wanted={wanted} picked={len(chosen)}",
                  flush=True)
            for chunk in chosen:
                sample_no += 1
                if args.no_llm:
                    continue
                context, neighbors = generation_context(chunk, corpus_by_id)
                query, error = generate_query(client, args.model, chunk, qtype, context)
                rounds = 1
                if not query:
                    excluded.append({"sample_id": f"cand-{sample_no:05d}", "domain": domain,
                                     "qtype": qtype, "chunk_id": chunk["chunk_id"],
                                     "reason": f"generation failed: {error}"})
                    continue
                for _ in range(args.max_regenerate_rounds):
                    issues, audit = cv.audit_query(query, chunk, qtype, neighbors)
                    if qtype == "hard_negative":
                        confusers = find_confusers(query, chunk, corpus, corpus_by_id)
                        if not confusers:
                            issues.append("hard-negative 未找到干扰候选（语料中无相似 chunk）")
                    if not issues:
                        break
                    rounds += 1
                    query, error = generate_query(client, args.model, chunk, qtype, context,
                                                  feedback="；".join(issues))
                    if not query:
                        break
                issues, audit = cv.audit_query(query, chunk, qtype, neighbors)
                confusers = []
                if qtype == "hard_negative":
                    confusers = find_confusers(query, chunk, corpus, corpus_by_id)
                    if not confusers:
                        issues.append("hard-negative 未找到干扰候选")
                # duplicate check
                dup = any(
                    cv.jaccard(cv.char_ngrams(query), cv.char_ngrams(other))
                    >= cv.AUDIT_THRESHOLDS["near_dup_reject"]
                    for other in accepted_queries
                )
                if dup:
                    issues.append("与已收录 query 近重复")
                if issues:
                    excluded.append({"sample_id": f"cand-{sample_no:05d}", "domain": domain,
                                     "qtype": qtype, "chunk_id": chunk["chunk_id"],
                                     "query": query, "reason": "；".join(issues)})
                    print(f"[excl] {domain}/{qtype} cand-{sample_no:05d}: {issues}", flush=True)
                    continue
                accepted_queries.append(query)
                record = {
                    "sample_id": f"cand-{sample_no:05d}",
                    "query": query,
                    "query_type": qtype,
                    "domain": domain,
                    "gold_document_id": chunk["document_id"],
                    "gold_document": chunk["filename"],
                    "gold_chunk_ids": [chunk["chunk_id"]],
                    "gold_chunk_index": int(chunk.get("chunk_index", -1)),
                    "neighbor_chunk_ids": [n["chunk_id"] for n in neighbors],
                    "source_text": chunk["original_content"],
                    "audit": audit,
                    "generation": {"model": args.model, "rounds": rounds,
                                   "context": ["title", "gold_chunk", "neighbors", "metadata"]},
                    "hard_negative_confusers": (
                        [{"document": c["filename"], "chunk_id": c["chunk_id"]} for c in confusers[:5]]
                        if qtype == "hard_negative" else []
                    ),
                }
                records.append(record)
                print(f"[ok] cand-{sample_no:05d} {domain}/{qtype} "
                      f"overlap={audit['overlap_ratio']} lcs={audit['lcs']} q={query[:38]}", flush=True)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    digest, _ = cv.sha256_of_records(records)
    args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
                        encoding="utf-8")
    meta = {
        "candidate_count": len(records),
        "excluded_count": len(excluded),
        "by_domain": dict(Counter(r["domain"] for r in records)),
        "by_type": dict(Counter(r["query_type"] for r in records)),
        "seed": args.seed,
        "model": args.model,
        "candidate_sha256": digest,
    }
    (OUT_DIR / "candidate_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8")
    print(f"[done] {len(records)} candidates -> {args.out}", flush=True)
    print(json.dumps(meta, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    main()
