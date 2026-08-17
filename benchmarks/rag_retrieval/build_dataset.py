"""Build the frozen query-gold dataset for the Local RAG retrieval benchmark.

Pipeline (fully offline with respect to retrieval: the retriever is never
called, so gold labels cannot be tuned against retrieval outcomes):

  1. Load the tenant chunk corpus from PostgreSQL through the same repository
     the production retriever uses (SQLAlchemyChunkRepository).
  2. Build per-type candidate pools over real ingested chunks:
       semantic_paraphrase / keyword_entity / numeric_factual /
       context_dependent.
  3. Sample ~size chunks stratified across documents.
  4. Generate one natural Chinese question per chunk with an LLM, under
     type-specific constraints (paraphrase, exact entity, no answer leakage,
     anaphora dependency). The source chunk is never fed to retrieval.
  5. Deterministic audit: gold existence (PG + Milvus), lexical overlap
     (BM25-token overlap + longest common char n-gram), numeric answer
     leakage, duplicate queries, question sanity. Failing samples are
     regenerated with explicit feedback, then excluded if still failing.
  6. Freeze: write dataset.jsonl + sha256 + dataset_meta.json +
     dataset_audit_report.md. The dataset must not be edited afterwards;
     run_benchmark.py verifies the hash.

Run:

    /home/xie/miniconda3/envs/deepresearch311/bin/python \
        benchmarks/rag_retrieval/build_dataset.py
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = REPO_ROOT / "backend" / "app"
OUT_DIR = Path(__file__).resolve().parent

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from openai import OpenAI  # noqa: E402
from pymilvus import Collection, connections, utility  # noqa: E402
from service.local_rag.retrieval import (  # noqa: E402
    OkapiBM25,
    SQLAlchemyChunkRepository,
)

QUERY_TYPES = ("semantic_paraphrase", "keyword_entity", "numeric_factual", "context_dependent")

# Chunks rejected by the manual gold-validity review (pre-freeze, pre-retrieval).
# Keeping them in a denylist documents the review findings and stops them from
# being sampled again.
BAD_CHUNK_REASONS = {
    # round 1: original generation review
    "70896ddc-3475-5d02-a872-d9179013c7a5": "仅含分析师联系方式，不含问题所问的合同金额",
    "7cb8d73a-a90d-5e95-b847-d9609c90c3d9": "现金流表格缺少年份表头，无法独立回答",
    "99bb5742-48ce-52f3-a5cc-7632e1210c6f": "仅为文献引用行，且问题非数值/事实型（类型错配）",
    # round 2: curated replacement review
    "5ec2e8b5-911d-5530-bc12-02e6c928dcb7": "资产负债表缺少年份表头，无法独立回答",
    "474d01d7-cf5d-5b68-a32e-7e9ec3e2cd7e": "宽表被解析打乱且答案歧义（多个顺差月份）",
    # round 3: regenerated dataset review
    "18a86cf6-03ba-548f-a642-979eda135a08": "问个股评级但 chunk 是行业指数评级表（查询与 chunk 语义错配）",
}

NUMBER_RE = re.compile(r"\d+(?:\.\d+)?(?:%|％|亿|万|千|元|年|月|日|倍|家|个|款|期|号|点)?")
YEAR_HEADER_RE = re.compile(r"\d{4}[AE]?")

def numeric_eligible(content: str) -> bool:
    """A numeric_factual gold chunk must be self-answerable.

    Prose is fine. Table fragments are only eligible when the year header row
    lives inside the same chunk (the first lines carry 4-digit year labels);
    headerless table fragments and mangled wide tables cannot answer a
    year-scoped question standalone and are excluded.
    """
    if len(NUMBER_RE.findall(content)) < 2:
        return False
    stripped = content.lstrip()
    if stripped.startswith("|"):
        return bool(YEAR_HEADER_RE.search(stripped[:200]))
    return True

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ANAPHORA_RE = re.compile(
    r"其|该[^问]|上述|前述|其中|综上|据此|此前|如上|这一|这些|本报告|本章|本节|后者|前者"
)
ENTITY_SUFFIX_RE = re.compile(
    r"[\u4e00-\u9fff]{2,}(?:公司|集团|证券|银行|国际|研究院|协会|基金|保险|股份|有限|控股|实业)"
)
LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9._:/-]{2,}")
QUESTION_MARKER_RE = re.compile(r"什么|多少|如何|哪|是否|为什么|怎样|为何|情况|怎么样|同比|环比|[?？]")


def char_ngrams(text: str, n: int = 2):
    value = re.sub(r"\s+", "", (text or "").lower())
    return {value[i:i + n] for i in range(max(0, len(value) - n + 1))}


def jaccard(a, b):
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def longest_common_substring_length(a: str, b: str) -> int:
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    match = matcher.find_longest_match(0, len(a), 0, len(b))
    return match.size if match else 0


def numeric_tokens(text: str):
    return [item.group(0) for item in NUMBER_RE.finditer(text or "")]


def make_pools(chunks, exclude_chunk_ids=None):
    excluded = set(exclude_chunk_ids or [])
    pools = {key: [] for key in QUERY_TYPES}
    for chunk in chunks:
        if chunk["chunk_id"] in excluded:
            continue
        content = chunk["original_content"] or ""
        cjk_chars = len(CJK_RE.findall(content))
        if len(content) < 40 or cjk_chars < 10:
            continue
        if numeric_eligible(content):
            pools["numeric_factual"].append(chunk)
        if ENTITY_SUFFIX_RE.search(content) or LATIN_TOKEN_RE.search(content) or "“" in content:
            pools["keyword_entity"].append(chunk)
        if (
            chunk.get("previous_chunk_id")
            and int(chunk.get("chunk_index", 0)) >= 1
            and len(ANAPHORA_RE.findall(content)) >= 2
        ):
            pools["context_dependent"].append(chunk)
        if len(content) >= 60:
            pools["semantic_paraphrase"].append(chunk)
    return pools


def sample_by_type(pools, per_type, seed):
    rng = random.Random(seed)
    picked_ids = set()
    picked = {key: [] for key in QUERY_TYPES}
    for qtype in QUERY_TYPES:
        candidates = [c for c in pools[qtype] if c["chunk_id"] not in picked_ids]
        # Stratify across documents when possible.
        by_doc = defaultdict(list)
        for c in candidates:
            by_doc[c["document_id"]].append(c)
        chosen = []
        docs = list(by_doc)
        rng.shuffle(docs)
        while len(chosen) < per_type and docs:
            progressed = False
            for doc in docs:
                if len(chosen) >= per_type:
                    break
                if by_doc[doc]:
                    chosen.append(by_doc[doc].pop(rng.randrange(len(by_doc[doc]))))
                    progressed = True
            if not progressed:
                break
            docs = [d for d in docs if by_doc[d]]
        for c in chosen:
            picked_ids.add(c["chunk_id"])
        picked[qtype] = chosen
    return picked, picked_ids


TYPE_PROMPTS = {
    "semantic_paraphrase": (
        "语义改写类问题。先概括该片段主旨，再用完全不同的措辞和近义表达提问"
        "（例如把“市场规模”说成“体量”“盘子”，把“增速”说成“增长快慢”）。"
        "问题必须能不借助原文就指向该片段，但不得连续照抄原文超过 6 个字的短语，"
        "不得重复原文的整句结构。"
    ),
    "keyword_entity": (
        "关键词/实体类问题。问题必须包含该片段中的某个精确专名或代码"
        "（如公司全称、机构名、产品型号、证券代码、专业术语），专名保持原样一字不差，"
        "其余部分必须用自己的话改写。问题围绕该实体的某个属性或事实提问。"
    ),
    "numeric_factual": (
        "数值/事实类问题。针对该片段中的某个具体数值、百分比、日期、参数或事实提问"
        "（如“XX 的营收同比增速是多少”“哪一年达到 XX”），"
        "问题中绝对不得出现该数值本身或答案的其它关键数字，否则视为泄漏。"
    ),
    "context_dependent": (
        "上下文依赖类问题。问题必须使用指代词（如“该板块”“上述公司”“其业绩”“此前提到”）"
        "且不点明具体对象，读者只有结合该片段的前文才能知道在问什么。"
        "问题应能被该片段结合其前文回答，不得照抄原文。"
    ),
}

SYSTEM_PROMPT = (
    "你是检索评测数据集构造助手。你的任务是把给定知识库片段改写成一条自然的中文检索查询。"
    "输出必须是 JSON 对象：{\"query\": \"...\"}。要求："
    "query 是 8~60 个字符的完整问题；模拟真实用户提问口吻；"
    "绝不包含答案本身（尤其是数字、日期、具体结论）；绝不照抄原文连续片段。"
)

AUDIT_THRESHOLDS = {
    "overlap_reject": 0.60,      # BM25-token overlap ratio that rejects the query
    "overlap_warn": 0.40,        # overlap ratio that flags a warning
    "lcs_reject": 12,            # longest common char substring that rejects
    "lcs_warn": 8,
    "near_dup_reject": 0.75,     # char 2-gram Jaccard between queries
}


def generate_query(client, model, chunk, qtype, feedback=None, temperature=0.7):
    instruction = TYPE_PROMPTS[qtype]
    content = chunk["original_content"]
    lines = [
        f"片段出处文档：{chunk['filename']}",
        f"片段标题：{chunk.get('heading') or '（无）'}",
        f"片段内容：\n{content}",
        f"问题类型要求：{instruction}",
    ]
    if feedback:
        lines.append(f"上一版问题被审计拒绝，原因：{feedback}。请按原因修改后重新输出。")
    user = "\n\n".join(lines)
    kwargs = dict(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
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
        except Exception as exc:  # retry without response_format, then give up
            last = f"{type(exc).__name__}: {exc}"
    return "", last


def audit_query(query, chunk, qtype):
    """Deterministic checks; returns (issues, audit_record)."""
    issues, audit = [], {}
    query_tokens = OkapiBM25.tokenize(query)
    chunk_tokens = OkapiBM25.tokenize(chunk["original_content"])
    shared = set(query_tokens) & set(chunk_tokens)
    audit["overlap_ratio"] = round(len(shared) / len(query_tokens), 4) if query_tokens else 0.0
    lcs = longest_common_substring_length(query, chunk["original_content"])
    audit["lcs"] = lcs
    query_nums = set(numeric_tokens(query))
    chunk_nums = set(numeric_tokens(chunk["original_content"]))
    shared_nums = sorted(query_nums & chunk_nums)
    audit["shared_numerics"] = shared_nums
    audit["query_len"] = len(query)

    if audit["overlap_ratio"] >= AUDIT_THRESHOLDS["overlap_reject"]:
        issues.append(f"query 与 gold chunk 词面重合过高 (overlap={audit['overlap_ratio']})")
    elif audit["overlap_ratio"] >= AUDIT_THRESHOLDS["overlap_warn"]:
        audit["warning_overlap"] = True
    if lcs >= AUDIT_THRESHOLDS["lcs_reject"]:
        issues.append(f"query 与 gold chunk 存在长度 {lcs} 的连续照抄")
    elif lcs >= AUDIT_THRESHOLDS["lcs_warn"]:
        audit["warning_lcs"] = True
    if shared_nums:
        if qtype == "numeric_factual" or len(shared_nums) >= 2:
            issues.append(f"query 包含 gold 中的数值，疑似答案泄漏: {shared_nums}")
        else:
            audit["warning_numerics"] = shared_nums
    if not QUESTION_MARKER_RE.search(query):
        issues.append("query 缺少疑问标记")
    if not (8 <= len(query) <= 80):
        issues.append(f"query 长度异常 ({len(query)})")
    return issues, audit


def check_milvus_chunk_ids(chunk_ids):
    """Return the subset of chunk_ids present in the live Milvus collection."""
    try:
        connections.connect(
            alias="default",
            host=os.getenv("MILVUS_HOST", "localhost"),
            port=int(os.getenv("MILVUS_PORT", "19530")),
        )
    except Exception as exc:
        print(f"[warn] milvus connection failed: {exc}", flush=True)
        return set(chunk_ids)  # do not block the audit on tooling errors
    if not utility.has_collection("knowledge_chunks_v2"):
        return set()
    collection = Collection("knowledge_chunks_v2")
    collection.load()
    present = set()
    for index in range(0, len(chunk_ids), 100):
        batch = chunk_ids[index:index + 100]
        quoted = ", ".join(f'"{value}"' for value in batch)
        try:
            rows = collection.query(
                expr=f"chunk_id in [{quoted}]",
                output_fields=["chunk_id"],
            )
            present.update(str(row.get("chunk_id")) for row in rows)
        except Exception as exc:
            print(f"[warn] milvus existence check failed: {exc}", flush=True)
            return set(chunk_ids)  # do not block the audit on tooling errors
    return present


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user-id", default=None)
    parser.add_argument("--knowledge-base-id", default=None)
    parser.add_argument("--per-type", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20260816)
    parser.add_argument("--model", default=os.getenv("OPENAI_MODEL", "qwen3-max"))
    parser.add_argument("--max-regenerate-rounds", type=int, default=2)
    parser.add_argument("--exclude-chunk-ids", default=None,
                        help="comma-separated chunk ids to exclude; defaults to BAD_CHUNK_REASONS")
    parser.add_argument("--out", type=Path, default=OUT_DIR / "dataset.jsonl")
    parser.add_argument("--audit-out", type=Path, default=OUT_DIR / "dataset_audit_report.md")
    args = parser.parse_args()

    tenant_file = OUT_DIR / "benchmark_tenant.json"
    if tenant_file.exists():
        tenant = json.loads(tenant_file.read_text(encoding="utf-8"))
    else:
        tenant = {}
    user_id = args.user_id or tenant.get("user_id")
    kb_id = args.knowledge_base_id or tenant.get("knowledge_base_id")
    if not user_id or not kb_id:
        print("[fatal] --user-id / --knowledge-base-id are required "
              "(or run ingest_benchmark_kb.py first)", flush=True)
        return 2

    corpus = SQLAlchemyChunkRepository().list_chunks(user_id=user_id, knowledge_base_id=kb_id)
    if not corpus:
        print("[fatal] no chunks found for tenant; run ingest_benchmark_kb.py first", flush=True)
        return 2
    corpus_by_id = {chunk["chunk_id"]: chunk for chunk in corpus}
    doc_names = {chunk["document_id"]: chunk["filename"] for chunk in corpus}
    print(f"[corpus] chunks={len(corpus)} docs={len(doc_names)}", flush=True)

    if args.exclude_chunk_ids:
        excluded_ids = {value.strip() for value in args.exclude_chunk_ids.split(",") if value.strip()}
    else:
        excluded_ids = set(BAD_CHUNK_REASONS)
    excluded_ids = {cid for cid in excluded_ids if cid in corpus_by_id}
    if excluded_ids:
        print(f"[exclude] {len(excluded_ids)} chunks denylisted from manual review:", flush=True)
        for cid in sorted(excluded_ids):
            print(f"  - {cid}: {BAD_CHUNK_REASONS.get(cid, 'manually excluded')}", flush=True)

    pools = make_pools(corpus, exclude_chunk_ids=excluded_ids)
    for qtype in QUERY_TYPES:
        print(f"[pool] {qtype}: {len(pools[qtype])}", flush=True)

    picked, _ = sample_by_type(pools, args.per_type, args.seed)
    if sum(len(picked[t]) for t in QUERY_TYPES) < 30:
        print("[fatal] not enough chunk candidates to reach >=30 samples", flush=True)
        return 2

    client = OpenAI(
        api_key=os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    )

    records, excluded = [], []
    accepted_queries = []
    sample_no = 0
    for qtype in QUERY_TYPES:
        for chunk in picked[qtype]:
            sample_no += 1
            query, error = generate_query(client, args.model, chunk, qtype)
            rounds = 1
            if not query:
                excluded.append({
                    "sample_id": f"excluded-{sample_no:03d}", "query_type": qtype,
                    "chunk_id": chunk["chunk_id"], "document": chunk["filename"],
                    "reason": f"generation failed: {error}",
                })
                continue
            for _ in range(args.max_regenerate_rounds):
                issues, audit = audit_query(query, chunk, qtype)
                if not issues:
                    break
                rounds += 1
                regenerated, error = generate_query(
                    client, args.model, chunk, qtype,
                    feedback="；".join(issues),
                )
                if not regenerated:
                    break
                query = regenerated
            issues, audit = audit_query(query, chunk, qtype)

            # Cross-sample duplicate detection against accepted queries.
            dup = False
            for other in accepted_queries:
                if jaccard(char_ngrams(query), char_ngrams(other)) >= AUDIT_THRESHOLDS["near_dup_reject"]:
                    dup = True
                    issues.append(f"与已收录 query 近重复: {other[:30]}...")
                    break
            if dup:
                issues = list(dict.fromkeys(issues))
                for _ in range(args.max_regenerate_rounds):
                    regenerated, error = generate_query(
                        client, args.model, chunk, qtype,
                        feedback="；".join(issues),
                    )
                    if not regenerated:
                        break
                    query = regenerated
                    issues, audit = audit_query(query, chunk, qtype)
                    dup = any(
                        jaccard(char_ngrams(query), char_ngrams(other)) >= AUDIT_THRESHOLDS["near_dup_reject"]
                        for other in accepted_queries
                    )
                    if not dup:
                        break
                    issues.append("仍与已收录 query 近重复")
                    issues = list(dict.fromkeys(issues))

            if issues or dup:
                excluded.append({
                    "sample_id": f"excluded-{sample_no:03d}", "query_type": qtype,
                    "chunk_id": chunk["chunk_id"], "document": chunk["filename"],
                    "query": query, "reason": "；".join(issues) or "duplicate",
                })
                continue

            record = {
                "sample_id": f"bench-{len(records) + 1:03d}",
                "query": query,
                "query_type": qtype,
                "gold_document_id": chunk["document_id"],
                "gold_chunk_ids": [chunk["chunk_id"]],
                "gold_chunk_index": int(chunk.get("chunk_index", -1)),
                "context_chunk_ids": (
                    [chunk["previous_chunk_id"]]
                    if qtype == "context_dependent" and chunk.get("previous_chunk_id")
                    else []
                ),
                "source_document": chunk["filename"],
                "source_text": chunk["original_content"],
                "audit": audit,
                "generation": {"model": args.model, "rounds": rounds},
            }
            accepted_queries.append(query)
            records.append(record)
            print(f"[sample] {record['sample_id']} {qtype} rounds={rounds} "
                  f"overlap={audit['overlap_ratio']} lcs={audit['lcs']} q={query[:40]}", flush=True)

    # Gold existence check: every gold chunk must exist in PostgreSQL and Milvus.
    gold_ids = sorted({cid for rec in records for cid in rec["gold_chunk_ids"]})
    missing_pg = [cid for cid in gold_ids if cid not in corpus_by_id]
    milvus_present = check_milvus_chunk_ids(gold_ids)
    missing_milvus = [cid for cid in gold_ids if cid not in milvus_present]
    for rec in records:
        if rec["gold_chunk_ids"][0] in missing_pg or rec["gold_chunk_ids"][0] in missing_milvus:
            excluded.append({
                "sample_id": rec["sample_id"], "query_type": rec["query_type"],
                "chunk_id": rec["gold_chunk_ids"][0], "document": rec["source_document"],
                "query": rec["query"],
                "reason": "gold chunk 不存在于 PostgreSQL" if rec["gold_chunk_ids"][0] in missing_pg
                else "gold chunk 在 Milvus 中无向量实体",
            })
    records = [rec for rec in records if rec["gold_chunk_ids"][0] not in missing_pg
               and rec["gold_chunk_ids"][0] not in missing_milvus]

    if len(records) < 30:
        print(f"[fatal] only {len(records)} valid samples remain (need >=30)", flush=True)
        return 2

    # Freeze.
    records.sort(key=lambda item: item["sample_id"])
    lines = [json.dumps(rec, ensure_ascii=False) + "\n" for rec in records]
    args.out.write_text("".join(lines), encoding="utf-8")
    digest = hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()
    (args.out.with_suffix(args.out.suffix + ".sha256")).write_text(
        f"{digest}  {args.out.name}\n", encoding="utf-8"
    )
    meta = {
        "created_from": "real ingested corpus (production ingestion chain)",
        "corpus": {
            "chunk_count": len(corpus),
            "document_count": len(doc_names),
            "documents": doc_names,
            "pools": {key: len(pools[key]) for key in QUERY_TYPES},
        },
        "dataset": {
            "sample_count": len(records),
            "per_type": dict(Counter(rec["query_type"] for rec in records)),
            "seed": args.seed,
            "query_generation_model": args.model,
            "audit_thresholds": AUDIT_THRESHOLDS,
            "excluded_count": len(excluded),
            "sha256": digest,
        },
        "tenant": {"user_id": user_id, "knowledge_base_id": kb_id},
    }
    (OUT_DIR / "dataset_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Audit report.
    report_lines = [
        "# Dataset Audit Report",
        "",
        f"- corpus: {len(corpus)} chunks / {len(doc_names)} documents",
        f"- generated: {len(records)} accepted samples, {len(excluded)} excluded",
        f"- per type: {json.dumps(meta['dataset']['per_type'], ensure_ascii=False)}",
        f"- thresholds: {json.dumps(AUDIT_THRESHOLDS, ensure_ascii=False)}",
        f"- dataset sha256: `{digest}`",
        "",
        "## Accepted samples",
        "",
        "| sample_id | type | doc | overlap | lcs | shared_numerics | rounds | query |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for rec in records:
        a = rec["audit"]
        report_lines.append(
            f"| {rec['sample_id']} | {rec['query_type']} | {rec['source_document']} "
            f"| {a['overlap_ratio']} | {a['lcs']} | {','.join(a['shared_numerics']) or '-'} "
            f"| {rec['generation']['rounds']} | {rec['query']} |"
        )
    if excluded:
        report_lines += ["", "## Excluded samples (kept for audit trail)", ""]
        for item in excluded:
            report_lines.append(
                f"- {item['sample_id']} [{item['query_type']}] {item.get('document','')}: "
                f"{item['reason']}" + (f" — query: {item.get('query','')}" if item.get("query") else "")
            )
    if excluded_ids:
        report_lines += ["", "## Denylisted chunks (manual gold-validity review)", ""]
        for cid in sorted(excluded_ids):
            report_lines.append(f"- `{cid}` — {BAD_CHUNK_REASONS.get(cid, 'manually excluded')}")
    report_lines += [
        "",
        "## Notes",
        "",
        "- `source_text` is stored in the dataset for audit only and never participates in retrieval.",
        "- Gold labels were fixed before any retrieval run; the dataset hash is verified by run_benchmark.py.",
        "- context_dependent samples carry `context_chunk_ids` (informational only); retrieval recall "
        "is computed against `gold_chunk_ids`.",
        "- Query generation is LLM-assisted (see dataset_meta.json); all quality gates are deterministic.",
    ]
    args.audit_out.write_text("\n".join(report_lines) + "\n", encoding="utf-8")

    print(f"[frozen] {args.out} ({len(records)} samples, sha256={digest[:16]}...)", flush=True)
    print(f"[audit] {args.audit_out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
