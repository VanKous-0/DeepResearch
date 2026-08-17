"""Shared helpers for Benchmark V2 dataset build / audit / run.

Deterministic corpus-side logic only. No LLM calls here (except the LLM client
factory used by the build script, which receives only title + gold chunk +
neighbors + metadata — never a full document).
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_ROOT = REPO_ROOT / "backend" / "app"
V2_DIR = Path(__file__).resolve().parents[1]

load_dotenv(REPO_ROOT / "backend" / ".env")
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from service.local_rag.retrieval import OkapiBM25, SQLAlchemyChunkRepository  # noqa: E402

QUERY_TYPES = (
    "semantic_paraphrase",
    "keyword_entity",
    "numeric_factual",
    "table_clause",
    "context_dependent",
    "hard_negative",
)

# ---- deterministic sub-domain classification by filename (title-based) ----
DOMAIN_RULES = [
    ("ai_digital", ["云计算", "综合算力", "具身智能", "人工智能", "数字化进展",
                    "算力互联网", "先进计算", "ai_index_report", "hai_ai_index",
                    "generative-ai"]),
    ("energy", ["Electricity_2026", "GlobalCriticalMinerals", "IRENA"]),
    ("manufacturing", ["智能工厂", "制造业数字化"]),
    ("automotive_mobility", ["智能网联汽车", "低空产业"]),
    ("medical_health", ["智能化医疗装备"]),
    ("frontier_digital_economy", [
        "脑机接口", "电信普遍服务", "无线经济", "量子信息", "信息光子",
        "科技创新和产业创新", "数字消费", "中国数字经济", "虚拟（增强）现实",
        "全球数字治理", "新一代智能终端",
    ]),
]
DOMAIN_FALLBACK = "frontier_digital_economy"

# ---- numeric / entity / table / anaphora / garbage patterns ----
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?(?:%|％|亿|万|千|元|年|月|日|倍|家|个|款|期|号|点)?")
YEAR_HEADER_RE = re.compile(r"\d{4}[AE]?")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
ANAPHORA_RE = re.compile(
    r"其|该[^问]|上述|前述|其中|综上|据此|此前|如上|这一|这些|本报告|本章|本节|后者|前者"
    r"|\b(?:its|it|this|these|that|they|their|the company|the sector|the report|the market)\b",
    re.IGNORECASE,
)
ENTITY_SUFFIX_RE = re.compile(
    r"[\u4e00-\u9fff]{2,}(?:公司|集团|证券|银行|国际|研究院|协会|基金|保险|股份|有限|控股|实业|大学|政府|部门|联盟)"
)
LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9._:/-]{2,}")
QUESTION_MARKER_RE = re.compile(r"什么|多少|如何|哪|是否|为什么|怎样|为何|情况|怎么样|同比|环比|[?？]")

# Garbage chunk signals: TOC / headers / footers / references / contact blocks.
GARBAGE_RE = re.compile(
    r"(目\s*录|contents|版权所有|版权归|执证编码|分析师：|研究助理：|"
    r"证券投资咨询执业资格|联系方式|联系电话|电子邮箱|@[a-z0-9.]+|"
    r"www\.|http|二维码|扫码|公众号|官网|报告日期|数据来源[:：]|"
    r"^参考文献$|^references$|请务必阅读正文|敬请关注|未经.*许可|"
    r"敬请扫描|如需阅读全文|页\s*码|^\s*\d+\s*$)",
    re.IGNORECASE,
)
TOC_LINE_RE = re.compile(r"\.{3,}\s*\d+\s*$|…+\s*\d+\s*$|^\s*\d+\s*[\.、．]\s*$")
# DocMind parses signed OSS image URLs (x-oss-process / security-token /
# Signature=...) out of some PDFs as chunk text — a corpus-wide contamination
# (4,406 / 23,249 chunks). Chunks whose content is mostly such a blob must not
# be used as gold.
URL_BLOB_RE = re.compile(r"[A-Za-z0-9+/=_\-]{50,}")
URL_BLOB_SIGNAL_RE = re.compile(r"x-oss-process|security-token|Signature=|x-oss-signature")


def load_tenant() -> dict:
    path = V2_DIR / "benchmark_tenant_v2.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_frozen() -> dict:
    return json.loads((V2_DIR / "kb_frozen.json").read_text(encoding="utf-8"))


def load_corpus() -> list[dict]:
    """The exact tenant corpus the production retriever sees."""
    tenant = load_tenant()
    return SQLAlchemyChunkRepository().list_chunks(
        user_id=tenant["user_id"], knowledge_base_id=tenant["knowledge_base_id"]
    )


def classify_domain(filename: str) -> str:
    for domain, keywords in DOMAIN_RULES:
        if any(keyword in filename for keyword in keywords):
            return domain
    return DOMAIN_FALLBACK


def classify_garbage(chunk: dict) -> tuple[bool, str]:
    content = chunk.get("original_content") or ""
    if len(content) < 30:
        return True, "too_short"
    first_lines = [line.strip() for line in content.splitlines() if line.strip()][:3]
    if first_lines and TOC_LINE_RE.search("\n".join(first_lines)):
        return True, "toc_line"
    if GARBAGE_RE.search(content[:500]) and not (clause_signal(content) and len(content) >= 120):
        return True, "boilerplate"
    # URL-blob contamination: chunk is mostly signed-URL junk
    blob_runs = URL_BLOB_RE.findall(content)
    blob_chars = sum(len(run) for run in blob_runs)
    nonspace = re.sub(r"\s+", "", content)
    if blob_chars and blob_chars / max(1, len(nonspace)) >= 0.35:
        return True, "url_blob"
    if URL_BLOB_SIGNAL_RE.search(content[:300]):
        return True, "url_blob_signal"
    return False, ""


def numeric_eligible(content: str) -> bool:
    if len(NUMBER_RE.findall(content)) < 2:
        return False
    stripped = content.lstrip()
    if stripped.startswith("|"):
        return bool(YEAR_HEADER_RE.search(stripped[:200]))
    return True


def is_table(content: str) -> bool:
    return content.lstrip().startswith("|")


def clause_signal(content: str) -> bool:
    return bool(re.search(r"第[一二三四五六七八九十百\d]+[条款]|办法|规定|标准|定义|范围|义务|权利", content))


def build_pool(chunk: dict, qtype: str) -> bool:
    content = chunk.get("original_content") or ""
    garbage, _ = classify_garbage(chunk)
    if garbage:
        return False
    cjk = len(CJK_RE.findall(content))
    latin = len(re.findall(r"[A-Za-z]", content))
    if qtype == "semantic_paraphrase":
        return len(content) >= 60 and (cjk >= 10 or latin >= 20) and not is_table(content)
    if qtype == "keyword_entity":
        return (ENTITY_SUFFIX_RE.search(content) or LATIN_TOKEN_RE.search(content)
                or "“" in content) and len(content) >= 40
    if qtype == "numeric_factual":
        return numeric_eligible(content)
    if qtype == "table_clause":
        return is_table(content) or clause_signal(content)
    if qtype == "context_dependent":
        return bool(chunk.get("previous_chunk_id")) and int(chunk.get("chunk_index", 0)) >= 1 \
            and len(ANAPHORA_RE.findall(content)) >= 2 and len(content) >= 50
    if qtype == "hard_negative":
        return len(content) >= 60
    return False


def char_ngrams(text: str, n: int = 2):
    value = re.sub(r"\s+", "", (text or "").lower())
    return {value[i:i + n] for i in range(max(0, len(value) - n + 1))}


def jaccard(a, b):
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def longest_common_substring_length(a: str, b: str) -> int:
    import difflib
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    match = matcher.find_longest_match(0, len(a), 0, len(b))
    return match.size if match else 0


def numeric_tokens(text: str):
    return [item.group(0) for item in NUMBER_RE.finditer(text or "")]


def tokenize(text: str):
    return OkapiBM25.tokenize(text or "")


# ---- precise text-similarity via minhash-32 over char 3-grams ----
MINHASH_K = 32
_STOPWORDS = set(
    "的了吗呢是吧在和有与及对就对都也等还或而于其该从向被把按比按照根据随着对于作为"
    "以及这些那些什么如何为什么怎样怎么样哪些哪个是否情况这那之得地着上"
)
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def meaningful_anchor_length(query: str) -> int:
    """Length of the query after removing years, stopwords and punctuation."""
    text = _YEAR_RE.sub("", query)
    text = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", text)
    for word in _STOPWORDS:
        text = text.replace(word, "")
    return len(text)


def chunk_signature(text: str) -> set:
    norm = re.sub(r"\s+", "", (text or "").lower())
    hashes = []
    for index in range(max(0, len(norm) - 2)):
        digest = hashlib.md5(norm[index:index + 3].encode("utf-8")).hexdigest()[:8]
        hashes.append(int(digest, 16))
    if len(hashes) <= MINHASH_K:
        return set(hashes)
    hashes.sort()
    return set(hashes[:MINHASH_K])


def sig_jaccard(a: set, b: set) -> float:
    return len(a & b) / MINHASH_K


AUDIT_THRESHOLDS = {
    "overlap_reject": 0.60,
    "overlap_warn": 0.40,
    "lcs_reject": 12,
    "lcs_warn": 8,
    "near_dup_reject": 0.75,
    "simple_len": 8,
    "year_ambiguity_docs": 4,
    "equiv_gold_token_jaccard": 0.60,
}


def audit_query(query: str, chunk: dict, qtype: str, neighbors: list[dict] | None = None) -> tuple[list[str], dict]:
    """Deterministic per-sample gates; returns (issues, audit_record)."""
    issues: list[str] = []
    audit: dict = {}
    query_tokens = tokenize(query)
    chunk_tokens = tokenize(chunk["original_content"])
    shared = set(query_tokens) & set(chunk_tokens)
    audit["overlap_ratio"] = round(len(shared) / len(query_tokens), 4) if query_tokens else 0.0
    audit["lcs"] = longest_common_substring_length(query, chunk["original_content"])
    query_nums = set(numeric_tokens(query))
    chunk_nums = set(numeric_tokens(chunk["original_content"]))
    shared_nums = sorted(query_nums & chunk_nums)
    audit["shared_numerics"] = shared_nums
    audit["query_len"] = len(query)

    if audit["overlap_ratio"] >= AUDIT_THRESHOLDS["overlap_reject"]:
        issues.append(f"词面重合过高 overlap={audit['overlap_ratio']}")
    elif audit["overlap_ratio"] >= AUDIT_THRESHOLDS["overlap_warn"]:
        audit["warning_overlap"] = True
    if audit["lcs"] >= AUDIT_THRESHOLDS["lcs_reject"]:
        issues.append(f"连续照抄 lcs={audit['lcs']}")
    elif audit["lcs"] >= AUDIT_THRESHOLDS["lcs_warn"]:
        audit["warning_lcs"] = True
    if shared_nums:
        if qtype == "numeric_factual" or len(shared_nums) >= 2:
            issues.append(f"答案数值泄漏 {shared_nums}")
        else:
            audit["warning_numerics"] = shared_nums
    if not QUESTION_MARKER_RE.search(query):
        issues.append("缺少疑问标记")
    if not (8 <= len(query) <= 90):
        issues.append(f"query 长度异常 ({len(query)})")

    # gold standalone answerability heuristics
    if qtype in ("numeric_factual",) and not chunk_nums:
        issues.append("numeric query 的 gold 无任何数值")
    if qtype == "keyword_entity" and not (
        ENTITY_SUFFIX_RE.search(chunk["original_content"])
        or LATIN_TOKEN_RE.search(chunk["original_content"]) or "“" in chunk["original_content"]
    ):
        issues.append("keyword query 的 gold 无实体特征")
    if qtype == "table_clause" and not (is_table(chunk["original_content"]) or clause_signal(chunk["original_content"])):
        issues.append("table_clause query 的 gold 非表格/条款")
    if qtype == "context_dependent" and not neighbors:
        issues.append("context query 缺少邻接上下文")

    # year ambiguity: a bare year shared by many docs is ambiguous unless query
    # carries another anchor (entity). Only advisory unless no anchor at all.
    years_in_query = set(re.findall(r"(?:19|20)\d{2}", query))
    if years_in_query and qtype != "hard_negative":
        audit["years_in_query"] = sorted(years_in_query)
    return issues, audit


def make_llm_client():
    from openai import OpenAI
    return OpenAI(
        api_key=os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    )


def sha256_of_records(records: list[dict]) -> str:
    lines = [json.dumps(rec, ensure_ascii=False) + "\n" for rec in records]
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest(), "".join(lines)


def domain_chunk_index(corpus: list[dict]) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = defaultdict(list)
    for chunk in corpus:
        index[classify_domain(chunk["filename"])].append(chunk)
    return index


def corpus_by_id(corpus: list[dict]) -> dict[str, dict]:
    return {chunk["chunk_id"]: chunk for chunk in corpus}


def type_pool_counts(corpus: list[dict]) -> dict[str, dict[str, int]]:
    by_domain = domain_chunk_index(corpus)
    out = {}
    for domain, chunks in by_domain.items():
        out[domain] = {qtype: sum(1 for c in chunks if build_pool(c, qtype)) for qtype in QUERY_TYPES}
    return out
