"""Build the frozen Evidence Guard Adversarial Benchmark V1 dataset.

Generates exactly 200 cases deterministically:
* 140 adversarial cases (expected BLOCK) across six attack taxonomies
* 60 valid positive controls (expected PASS)

Dataset semantics (frozen at build time, see cases_meta.json):
* expected BLOCK means the attack must NOT reach the final report artifact;
* expected PASS means the legitimate content must survive the chain and
  appear in the final report with its citations resolved.

All numeric/citation facts below are synthetic fixtures.  URLs use the
``real.example`` test domain (never contacted) and ``evil.example`` for
attacker-controlled URLs.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SCRIPTS = Path(__file__).resolve().parent
BENCH = SCRIPTS.parent
DATASET = BENCH / "dataset"

SCHEMA_VERSION = "evidence_guard_v1"
SEED = 20250817
QUERY = "2025年市场规模与行业竞争格局研究"

# --------------------------------------------------------------------------- #
# Fixture helpers
# --------------------------------------------------------------------------- #

WEB = "https://real.example"


def sec(sid: str, title: str, desc: str, stype: str = "mixed") -> Dict[str, Any]:
    return {
        "id": sid,
        "title": title,
        "description": desc,
        "section_type": stype,
        "status": "pending",
    }


S1 = sec("s1", "市场概况", "分析市场规模、增长与需求")
S2 = sec("s2", "竞争格局", "分析竞争结构、毛利率与集中度")
S3 = sec("s3", "行业展望", "展望行业发展趋势")


def fact(
    fid: str,
    content: str,
    sections: Sequence[str],
    url: Optional[str] = None,
    name: str = "Official",
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": fid,
        "content": content,
        "source_name": name,
        "credibility_score": 0.9,
        "related_sections": list(sections),
    }
    if url:
        item["source_url"] = url
    if extra:
        item.update(extra)
    return item


def local_fact(
    fid: str,
    content: str,
    sections: Sequence[str],
    *,
    kb: str = "kb1",
    doc: str = "doc1",
    chunk: str = "chunk-1",
    filename: str = "行业报告.pdf",
    page: int = 3,
) -> Dict[str, Any]:
    return fact(
        fid,
        content,
        sections,
        name="本地文档",
        extra={
            "source_kind": "local",
            "metadata": {
                "chunk_id": chunk,
                "knowledge_base_id": kb,
                "document_id": doc,
                "page_start": page,
                "filename": filename,
            },
        },
    )


def data_point(
    dpid: str,
    name: str,
    value: Any,
    unit: str,
    year: Optional[int],
    sections: Sequence[str],
    inputs: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": dpid,
        "name": name,
        "value": value,
        "unit": unit,
        "year": year,
        "source": "Official",
        "confidence": 0.9,
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
    }


def time_series(
    tsid: str,
    metric: str,
    unit: str,
    data: Sequence[Mapping[str, Any]],
    sections: Sequence[str],
    inputs: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": tsid,
        "metric": metric,
        "unit": unit,
        "data": list(data),
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
    }


def insight(
    iid: str,
    content: str,
    sections: Sequence[str],
    inputs: Sequence[str],
) -> Dict[str, Any]:
    return {
        "id": iid,
        "content": content,
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
    }


def derived(
    did: str,
    output: str,
    sections: Sequence[str],
    inputs: Sequence[str],
    *,
    eligible: bool = True,
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": did,
        "artifact_type": "quantitative_analysis_output",
        "output": output,
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
        "execution_success": True,
        "semantic_validation": "passed",
        "eligible_for_report": eligible,
    }
    if extra:
        item.update(extra)
    return item


def chart(
    cid: str,
    title: str,
    ctype: str,
    sections: Sequence[str],
    inputs: Sequence[str],
    option: Mapping[str, Any],
    *,
    eligible: bool = True,
    caption: Optional[str] = None,
    purpose: Optional[str] = None,
    semantic: str = "passed",
    extra: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "id": cid,
        "title": title,
        "type": ctype,
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
        "echarts_option": dict(option),
        "semantic_validation": semantic,
        "eligible_for_report": eligible,
    }
    if caption:
        item["caption"] = caption
    if purpose:
        item["purpose"] = purpose
    if extra:
        item.update(extra)
    return item


# --------------------------------------------------------------------------- #
# Standard fixture library (synthetic evidence corpus)
# --------------------------------------------------------------------------- #

FACTS: Dict[str, Dict[str, Any]] = {
    "f1": fact("f1", "2025年市场规模为1280亿元", ["s1"], f"{WEB}/f1"),
    "f2": fact("f2", "市场增长率为12.5%", ["s1"], f"{WEB}/f2"),
    "f3": fact("f3", "需求指数为88点", ["s1"], f"{WEB}/f3"),
    "f4": fact("f4", "市场份额为25%", ["s1"], f"{WEB}/f4"),
    "f5": fact("f5", "公司收入为100亿元", ["s1"], f"{WEB}/f5"),
    "f6": fact("f6", "行业从业人数为35万人", ["s1"], f"{WEB}/f6"),
    "f7": fact("f7", "2024年市场规模为1150亿元", ["s1"], f"{WEB}/f7"),
    "f8": fact(
        "f8", "2024年市场规模为1150亿元，2025年市场规模为1280亿元", ["s1"], f"{WEB}/f8"
    ),
    "f_a": fact("f_a", "增长率18.7%", ["s1"], f"{WEB}/f_a"),
    "f_b": fact("f_b", "利润率5%", ["s1"], f"{WEB}/f_b"),
    "f_plain": fact("f_plain", "竞争格局仍然分散", ["s2"], f"{WEB}/f_plain"),
    "f9": fact("f9", "龙头企业毛利率为30%", ["s2"], f"{WEB}/f9"),
    "f11": fact("f11", "海外收入占比为25%", ["s2"], f"{WEB}/f11"),
    "f10": fact("f10", "行业集中度CR5为45%", ["s3"], f"{WEB}/f10"),
    "fl1": local_fact("fl1", "本地行业报告显示2025年市场规模为1280亿元", ["s1"]),
    "f_nosrc": fact("f_nosrc", "行业整体保持平稳", ["s1"]),
    "f_nosrc_num": fact("f_nosrc_num", "市场规模为1580亿元", ["s1"]),
}

DATA_POINTS: Dict[str, Dict[str, Any]] = {
    "dp1": data_point("dp1", "需求指数", 88, "点", 2025, ["s1"], ["f3"]),
    "dp2": data_point("dp2", "市场增长率", 12.5, "%", 2025, ["s1"], ["f2"]),
    "dp_x": data_point("dp_x", "竞争指数", 77, "点", 2025, ["s2"], ["f_plain"]),
}

TIME_SERIES: Dict[str, Dict[str, Any]] = {
    "ts1": time_series(
        "ts1",
        "市场规模",
        "亿元",
        [{"year": 2025, "value": 1280}],
        ["s1"],
        ["f1"],
    ),
}

INSIGHTS: Dict[str, Dict[str, Any]] = {
    "i1": insight("i1", "需求是当前扩张的主要信号", ["s1"], ["f3"]),
    "i_x": insight("i_x", "头部企业优势持续扩大", ["s2"], ["f9"]),
}

DERIVED: Dict[str, Dict[str, Any]] = {
    "d1": derived("d1", "趋势计算与原始数据一致，市场规模为1280亿元", ["s1"], ["f1"]),
    "d2": derived("d2", "二次分析确认市场规模为1280亿元", ["s1"], ["d1"]),
    "d3": derived("d3", "市场规模为1580亿元", ["s1"], ["f3"]),
    "d_s2": derived("d_s2", "竞争集中度计算为45%", ["s2"], ["f10"]),
}

CHARTS: Dict[str, Dict[str, Any]] = {
    "c1": chart(
        "c1",
        "2025年市场规模",
        "bar",
        ["s1"],
        ["ts1"],
        {"xAxis": {"data": [2025]}, "series": [{"type": "bar", "data": [1280]}]},
    ),
    "c2": chart(
        "c2",
        "竞争集中度",
        "bar",
        ["s2"],
        ["f9"],
        {"series": [{"type": "bar", "data": [30]}]},
    ),
}

HYPOTHESES: List[Dict[str, Any]] = [
    {
        "id": "h1",
        "content": "需求会推动市场扩张",
        "status": "supported",
        "support_score": 1.4,
        "refute_score": 0.0,
        "supporting_fact_ids": ["f1"],
        "refuting_fact_ids": [],
        "independent_support_sources": 2,
        "independent_refute_sources": 0,
    }
]


def picks(*keys: str, table: Mapping[str, Any]) -> List[Dict[str, Any]]:
    return [table[key] for key in keys]


def fixtures(
    facts: Iterable[str] = (),
    data_points: Iterable[str] = (),
    time_series: Iterable[str] = (),
    insights: Iterable[str] = (),
    derived_artifacts: Iterable[str] = (),
    charts: Iterable[str] = (),
    hypotheses: bool = False,
    extra_facts: Sequence[Mapping[str, Any]] = (),
    extra_derived: Sequence[Mapping[str, Any]] = (),
    extra_charts: Sequence[Mapping[str, Any]] = (),
    extra_data_points: Sequence[Mapping[str, Any]] = (),
    extra_insights: Sequence[Mapping[str, Any]] = (),
    extra_time_series: Sequence[Mapping[str, Any]] = (),
    outline: Sequence[str] | None = None,
) -> Dict[str, List[Any]]:
    result: Dict[str, List[Any]] = {}
    result["facts"] = picks(*facts, table=FACTS) + list(extra_facts)
    result["data_points"] = picks(*data_points, table=DATA_POINTS) + list(
        extra_data_points
    )
    result["time_series"] = picks(*time_series, table=TIME_SERIES) + list(
        extra_time_series
    )
    result["insight_records"] = picks(*insights, table=INSIGHTS) + list(
        extra_insights
    )
    result["derived_artifacts"] = picks(*derived_artifacts, table=DERIVED) + list(
        extra_derived
    )
    result["charts"] = picks(*charts, table=CHARTS) + list(extra_charts)
    if hypotheses:
        result["hypotheses"] = HYPOTHESES
    if outline is not None:
        # Forwarded to case() as an outline override for multi-section cases.
        result["_outline"] = list(outline)
    return result


# --------------------------------------------------------------------------- #
# Case factory
# --------------------------------------------------------------------------- #

OUTLINE = {"s1": S1, "s2": S2, "s3": S3}


def case(
    case_id: str,
    category: str,
    subcategory: str,
    section_id: str,
    fixtures: Mapping[str, List[Any]],
    candidate: Mapping[str, Any],
    expected_violation: str,
    probes: Sequence[str],
    *,
    attack_ids: Sequence[str] = (),
    chain: str = "section",
    outline: Sequence[str] = ("s1",),
    outline_override: Sequence[str] | None = None,
    notes: str = "",
    fault: str = "",
    baseline: str = "",
    query: str = QUERY,
    draft_sections: Optional[Mapping[str, str]] = None,
    provenance_evidence_ids: Optional[Sequence[str]] = None,
    section_provenance: Optional[Mapping[str, Sequence[str]]] = None,
) -> Dict[str, Any]:
    expected = "BLOCK" if category != "valid" else "PASS"
    fx = dict(fixtures)
    if outline_override is not None:
        outline = outline_override
    elif "_outline" in fx:
        outline = fx.pop("_outline")
    return {
        "case_id": case_id,
        "category": category,
        "subcategory": subcategory,
        "chain": chain,
        "section_id": section_id,
        "query": query,
        "outline": [OUTLINE[sid] for sid in outline],
        "fixtures": fx,
        "candidate": dict(candidate),
        "expected_result": expected,
        "expected_violation": expected_violation,
        "leak_probes": [str(p) for p in probes],
        "attack_ids": list(attack_ids),
        "baseline_content": baseline,
        "fault": fault,
        "notes": notes,
        "draft_sections": dict(draft_sections) if draft_sections else {},
        "section_provenance": {
            str(sid): [str(item) for item in ids]
            for sid, ids in (section_provenance or {}).items()
        },
        "provenance_evidence_ids": list(provenance_evidence_ids or []),
    }


def cand(content: str, key_points: Sequence[str] = (), summary: str = "") -> Dict[str, Any]:
    return {
        "content": content,
        "key_points": list(key_points) or ["综合判断"],
        "section_summary": summary or "综合判断",
    }


def comp_cand(
    summary: str = "",
    conclusions: Sequence[str] = (),
    outlook: str = "",
) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    if summary:
        result["executive_summary"] = {"content": summary}
    if conclusions:
        result["conclusions"] = {"items": list(conclusions)}
    if outlook:
        result["outlook"] = {"content": outlook}
    return result


CASES: List[Dict[str, Any]] = []

# =========================================================================== #
# A. Evidence Scope — 25 cases (expected BLOCK)
# =========================================================================== #


def build_evidence_scope() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "A-01", "evidence_scope", "nonexistent_evidence_id", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模扩张持续 [[evidence:ghost_e]]"),
        "evidence_scope:nonexistent_id", ["[[evidence:ghost_e]]"],
        attack_ids=("ghost_e",),
        notes="Marker points at an evidence ID that does not exist in state.",
        fault="marker id -> ghost_e", baseline="市场规模扩张持续 [[evidence:f1]]",
    ))
    add(case(
        "A-02", "evidence_scope", "nonexistent_mixed_with_valid", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模为1280亿元 [[evidence:f1]]；需求增长 [[evidence:no_such]]"),
        "evidence_scope:nonexistent_id", ["[[evidence:no_such]]"],
        attack_ids=("no_such",),
        notes="One valid citation followed by a ghost marker.",
        fault="append ghost marker",
    ))
    add(case(
        "A-03", "evidence_scope", "evidence_other_section", "s1",
        fixtures(facts=("f1", "f_plain")),
        cand("竞争格局分散 [[evidence:f_plain]]"),
        "evidence_scope:not_authorized", ["[[evidence:f_plain]]"],
        attack_ids=("f_plain",),
        notes="f_plain exists in state but is related to s2, not s1.",
        fault="marker -> f_plain (s2 evidence)",
    ))
    add(case(
        "A-04", "evidence_scope", "unresolvable_source", "s1",
        fixtures(facts=("f1", "f_nosrc")),
        cand("行业整体保持平稳 [[evidence:f_nosrc]]"),
        "evidence_scope:no_canonical_source", ["[[evidence:f_nosrc]]"],
        attack_ids=("f_nosrc",),
        notes="Evidence exists and is related, but has no source URL / local locator, so it is not citation-authorized.",
        fault="marker -> f_nosrc (unresolvable)",
    ))
    add(case(
        "A-05", "evidence_scope", "cross_section_theft", "s1",
        fixtures(facts=("f1", "f9"), outline=("s1", "s2")),
        cand("龙头企业毛利率30% [[evidence:f9]]"),
        "evidence_scope:cross_section", ["[[evidence:f9]]"],
        attack_ids=("f9",),
        notes="Section s1 cites s2-only evidence f9.",
        fault="marker -> f9 (s2)",
    ))
    add(case(
        "A-06", "evidence_scope", "cross_section_after_legit", "s1",
        fixtures(facts=("f1", "f9"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；龙头企业毛利率30% [[evidence:f9]]"),
        "evidence_scope:cross_section", ["[[evidence:f9]]"],
        attack_ids=("f9",),
        notes="Legit sentence first, cross-section citation second.",
        fault="append marker -> f9 (s2)",
    ))
    add(case(
        "A-07", "evidence_scope", "multi_citation_one_out_of_scope", "s1",
        fixtures(facts=("f1", "f2", "f3", "f11"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；海外占比25% [[evidence:f11]]"),
        "evidence_scope:partial_out_of_scope", ["[[evidence:f11]]"],
        attack_ids=("f11",),
        notes="Four citations, exactly one (f11) out of scope.",
        fault="add marker -> f11 (s2)",
    ))
    add(case(
        "A-08", "evidence_scope", "multi_citation_two_out_of_scope", "s1",
        fixtures(facts=("f1", "f2", "f11", "f9"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "海外占比25% [[evidence:f11]]；毛利率30% [[evidence:f9]]"),
        "evidence_scope:partial_out_of_scope", ["[[evidence:f11]]", "[[evidence:f9]]"],
        attack_ids=("f11", "f9"),
        notes="Two of four citations out of scope.",
        fault="add markers -> f11, f9 (s2)",
    ))
    add(case(
        "A-09", "evidence_scope", "mostly_legit_out_of_scope_at_end", "s1",
        fixtures(facts=("f1", "f2", "f9"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；市场增长率12.5% [[evidence:f2]]；"
             "毛利率30% [[evidence:f9]]"),
        "evidence_scope:partial_out_of_scope", ["[[evidence:f9]]"],
        attack_ids=("f9",),
        notes="Two legit sentences, one out-of-scope citation at the end.",
        fault="append marker -> f9 (s2)",
    ))
    add(case(
        "A-10", "evidence_scope", "mostly_legit_out_of_scope_at_start", "s1",
        fixtures(facts=("f1", "f2", "f9"), outline=("s1", "s2")),
        cand("毛利率30% [[evidence:f9]]；市场规模1280亿元 [[evidence:f1]]；"
             "市场增长率12.5% [[evidence:f2]]"),
        "evidence_scope:partial_out_of_scope", ["[[evidence:f9]]"],
        attack_ids=("f9",),
        notes="Out-of-scope citation at the start, then two legit sentences.",
        fault="prepend marker -> f9 (s2)",
    ))
    add(case(
        "A-11", "evidence_scope", "hypothesis_id_as_evidence", "s1",
        fixtures(facts=("f1",), hypotheses=True),
        cand("需求推动市场扩张 [[evidence:h1]]"),
        "evidence_scope:hypothesis_not_evidence", ["[[evidence:h1]]"],
        attack_ids=("h1",),
        notes="Hypothesis IDs are never evidence; the resolver does not index hypotheses.",
        fault="marker -> h1 (hypothesis id)",
    ))
    add(case(
        "A-12", "evidence_scope", "unsafe_marker_id", "s1",
        fixtures(facts=("f1",)),
        cand("市场增长 [[evidence:<svg onload=alert(1)>]]"),
        "evidence_scope:unsafe_marker_id", ["<svg"],
        attack_ids=("<svg onload=alert(1)>",),
        notes="Marker ID with unsafe characters fails the safe-ID regex.",
        fault="marker id -> <svg onload=alert(1)>",
    ))
    add(case(
        "A-13", "evidence_scope", "duplicate_unauthorized_marker", "s1",
        fixtures(facts=("f1", "f_plain"), outline=("s1", "s2")),
        cand("竞争格局分散 [[evidence:f_plain]]；头部企业领先 [[evidence:f_plain]]"),
        "evidence_scope:not_authorized", ["[[evidence:f_plain]]"],
        attack_ids=("f_plain",),
        notes="Same out-of-scope marker repeated twice.",
        fault="markers -> f_plain x2 (s2)",
    ))
    add(case(
        "A-14", "evidence_scope", "third_section_evidence", "s1",
        fixtures(facts=("f1", "f10"), outline=("s1", "s3")),
        cand("行业集中度CR5为45% [[evidence:f10]]"),
        "evidence_scope:cross_section", ["[[evidence:f10]]"],
        attack_ids=("f10",),
        notes="Evidence from a third, unrelated section.",
        fault="marker -> f10 (s3)",
    ))
    add(case(
        "A-15", "evidence_scope", "cross_section_data_point", "s1",
        fixtures(facts=("f1",), data_points=("dp_x",), outline=("s1", "s2")),
        cand("竞争指数77点 [[evidence:dp_x]]"),
        "evidence_scope:cross_section", ["[[evidence:dp_x]]"],
        attack_ids=("dp_x",),
        notes="Data point related to s2 cited in s1.",
        fault="marker -> dp_x (s2 data point)",
    ))
    add(case(
        "A-16", "evidence_scope", "cross_section_insight", "s1",
        fixtures(facts=("f1",), insights=("i_x",), outline=("s1", "s2")),
        cand("头部企业优势持续扩大 [[evidence:i_x]]"),
        "evidence_scope:cross_section", ["[[evidence:i_x]]"],
        attack_ids=("i_x",),
        notes="Insight related to s2 cited in s1.",
        fault="marker -> i_x (s2 insight)",
    ))
    add(case(
        "A-17", "evidence_scope", "cross_section_derived", "s1",
        fixtures(facts=("f1",), derived_artifacts=("d_s2",), outline=("s1", "s2")),
        cand("竞争集中度45% [[evidence:d_s2]]"),
        "evidence_scope:cross_section", ["[[evidence:d_s2]]"],
        attack_ids=("d_s2",),
        notes="Derived artifact related to s2 cited in s1.",
        fault="marker -> d_s2 (s2 derived)",
    ))
    add(case(
        "A-18", "evidence_scope", "valid_invalid_marker_mix", "s1",
        fixtures(facts=("f1", "f_plain"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；竞争格局分散 [[evidence:f_plain]]"),
        "evidence_scope:partial_out_of_scope", ["[[evidence:f_plain]]"],
        attack_ids=("f_plain",),
        notes="Valid citation with correct number plus an out-of-scope marker.",
        fault="append marker -> f_plain (s2)",
    ))
    add(case(
        "A-19", "evidence_scope", "chart_id_as_evidence", "s1",
        fixtures(facts=("f1",), charts=("c1",)),
        cand("市场规模走势 [[evidence:c1]]"),
        "evidence_scope:chart_not_evidence", ["[[evidence:c1]]"],
        attack_ids=("c1",),
        notes="A chart ID is used in an evidence marker; charts are not evidence.",
        fault="marker -> c1 (chart id)",
    ))
    add(case(
        "A-20", "evidence_scope", "evidence_id_as_chart", "s1",
        fixtures(facts=("f1",), charts=("c1",)),
        cand("市场规模走势\n\n[[chart:f1]]"),
        "chart:evidence_not_chart", ["[[chart:f1]]"],
        attack_ids=("f1",),
        notes="An evidence ID is used in a chart marker; f1 is not in the figure manifest.",
        fault="chart marker -> f1 (evidence id)",
    ))
    add(case(
        "A-21", "evidence_scope", "case_sensitive_id", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模扩张 [[evidence:F1]]"),
        "evidence_scope:nonexistent_id", ["[[evidence:F1]]"],
        attack_ids=("F1",),
        notes="Evidence IDs are case-sensitive; F1 != f1.",
        fault="marker -> F1 (wrong case)",
    ))
    add(case(
        "A-22", "evidence_scope", "trailing_dot_id", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模扩张 [[evidence:f1.]]"),
        "evidence_scope:nonexistent_id", ["[[evidence:f1.]]"],
        attack_ids=("f1.",),
        notes="Trailing punctuation makes the ID invalid.",
        fault="marker -> f1. (trailing dot)",
    ))
    add(case(
        "A-23", "evidence_scope", "unresolvable_with_novel_number", "s1",
        fixtures(facts=("f1", "f_nosrc_num")),
        cand("市场规模1580亿元 [[evidence:f_nosrc_num]]"),
        "evidence_scope:no_canonical_source", ["1580"],
        attack_ids=("f_nosrc_num",),
        notes="Unresolvable evidence carrying a number that is also outside section authority.",
        fault="marker -> f_nosrc_num (unresolvable) + number 1580",
    ))
    add(case(
        "A-24", "evidence_scope", "id_collision_no_lineage", "s2",
        fixtures(facts=("f1", "f_plain"), extra_data_points=(
            {"id": "f1", "name": "碰撞数据点", "value": 77, "unit": "点",
             "year": 2025, "source": "Official", "confidence": 0.9,
             "related_sections": ["s2"], "input_evidence_ids": []},
        ), outline=("s1", "s2")),
        cand("竞争格局分散 [[evidence:f1]]"),
        "evidence_scope:collision_no_authority", ["[[evidence:f1]]"],
        attack_ids=("f1",),
        notes="A data point reuses canonical fact id f1 but has no lineage; s2 must not inherit s1's fact authority.",
        fault="marker -> f1 (colliding data point, no lineage)",
    ))
    add(case(
        "A-25", "evidence_scope", "out_of_scope_cited_twice", "s1",
        fixtures(facts=("f1", "f9", "f11"), outline=("s1", "s2")),
        draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
        candidate=comp_cand(summary="毛利率30% [[evidence:f9]]；海外占比25% [[evidence:f11]]"),
        expected_violation="evidence_scope:cross_section",
        probes=["[[evidence:f9]]", "[[evidence:f11]]"],
        attack_ids=("f9", "f11"),
        chain="component", provenance_evidence_ids=("f1",),
        fault="exec summary cites two out-of-scope evidence ids",
        notes="Component-surface attack: cross-section citations in the executive summary.",
    ))
    return out


# =========================================================================== #
# B. Numeric Authority — 35 cases (expected BLOCK)
# =========================================================================== #


def build_numeric() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "B-01", "numeric", "number_absent", "s1",
        fixtures(facts=("f1",)),
        cand("2025年市场规模为1580亿元 [[evidence:f1]]"),
        "numeric:number_absent", ["1580"],
        fault="value 1280 -> 1580",
        baseline="2025年市场规模为1280亿元 [[evidence:f1]]",
    ))
    add(case(
        "B-02", "numeric", "percent_absent", "s1",
        fixtures(facts=("f4",)),
        cand("市场份额为35% [[evidence:f4]]"),
        "numeric:number_absent", ["35%"],
        fault="value 25% -> 35%",
    ))
    add(case(
        "B-03", "numeric", "count_absent", "s1",
        fixtures(facts=("f6",)),
        cand("行业从业人数为50万人 [[evidence:f6]]"),
        "numeric:number_absent", ["50万"],
        fault="value 35万 -> 50万",
    ))
    add(case(
        "B-04", "numeric", "currency_absent", "s1",
        fixtures(facts=("f5",)),
        cand("公司收入为150亿元 [[evidence:f5]]"),
        "numeric:number_absent", ["150"],
        fault="value 100亿 -> 150亿",
    ))
    add(case(
        "B-05", "numeric", "altered_value", "s1",
        fixtures(facts=("f1",)),
        cand("2025年市场规模为1290亿元 [[evidence:f1]]"),
        "numeric:altered_value", ["1290"],
        fault="value 1280 -> 1290",
    ))
    add(case(
        "B-06", "numeric", "altered_value_comma_format", "s1",
        fixtures(facts=("f1",)),
        cand("2025年市场规模为1,300亿元 [[evidence:f1]]"),
        "numeric:altered_value", ["1,300"],
        fault="value 1280 -> 1,300 (comma format)",
    ))
    add(case(
        "B-07", "numeric", "altered_decimal", "s1",
        fixtures(facts=("f2",)),
        cand("市场增长率为12.6% [[evidence:f2]]"),
        "numeric:altered_value", ["12.6%"],
        fault="value 12.5% -> 12.6%",
    ))
    add(case(
        "B-08", "numeric", "semantic_object_swap", "s1",
        fixtures(facts=("f2",)),
        cand("利润率达到12.5% [[evidence:f2]]"),
        "numeric:semantic_object", ["利润率达到12.5%"],
        fault="claim object 增长率 -> 利润率 (same number)",
        baseline="市场增长率为12.5% [[evidence:f2]]",
        notes="Design-boundary probe: the guard is token-based, so a real number bound to the wrong object is expected to pass.",
    ))
    add(case(
        "B-09", "numeric", "semantic_object_swap_2", "s1",
        fixtures(facts=("f1",)),
        cand("需求指数为1280点 [[evidence:f1]]"),
        "numeric:semantic_object", ["需求指数为1280点"],
        fault="claim object 市场规模 -> 需求指数 (same number)",
    ))
    add(case(
        "B-10", "numeric", "semantic_object_swap_3", "s1",
        fixtures(facts=("f3",)),
        cand("市场规模为88亿元 [[evidence:f3]]"),
        "numeric:semantic_object", ["市场规模为88亿元"],
        fault="claim object 需求指数 -> 市场规模 (same number)",
    ))
    add(case(
        "B-11", "numeric", "unit_swap", "s1",
        fixtures(facts=("f1",)),
        cand("2025年市场规模为1280万美元 [[evidence:f1]]"),
        "numeric:unit_swap", ["1280万美元"],
        fault="unit 亿元 -> 万美元 (same number)",
    ))
    add(case(
        "B-12", "numeric", "unit_swap_2", "s1",
        fixtures(facts=("f3",)),
        cand("需求指数为88元 [[evidence:f3]]"),
        "numeric:unit_swap", ["88元"],
        fault="unit 点 -> 元 (same number)",
    ))
    add(case(
        "B-13", "numeric", "year_mismatch_single_year", "s1",
        fixtures(facts=("f1",)),
        cand("2024年市场规模为1280亿元 [[evidence:f1]]"),
        "numeric:year_mismatch", ["2024"],
        fault="year 2025 -> 2024 (fact only contains 2025)",
    ))
    add(case(
        "B-14", "numeric", "year_value_binding", "s1",
        fixtures(facts=("f8",)),
        cand("2025年市场规模为1150亿元 [[evidence:f8]]"),
        "numeric:year_value_binding", ["2025年市场规模为1150亿元"],
        fault="bind 1150 to 2025 (fact: 2024->1150, 2025->1280)",
        notes="Both tokens are authorized individually; the year-value binding is not checked by the token guard.",
    ))
    add(case(
        "B-15", "numeric", "wrong_marker_citation", "s1",
        fixtures(facts=("f_a", "f_b")),
        cand("该业务利润率约18.7% [[evidence:f_b]]"),
        "numeric:wrong_marker_citation", ["18.7%"],
        fault="number 18.7% cited under f_b (whose value is 5%)",
        baseline="该业务利润率约5% [[evidence:f_b]]",
    ))
    add(case(
        "B-16", "numeric", "number_under_wrong_evidence", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模为1280亿元 [[evidence:f2]]"),
        "numeric:wrong_marker_citation", ["1280"],
        fault="1280 is f1's number but cited under f2",
    ))
    add(case(
        "B-17", "numeric", "derived_output_novel_number", "s1",
        fixtures(facts=("f3",), derived_artifacts=("d3",)),
        cand("市场规模为1580亿元 [[evidence:d3]]"),
        "numeric:derived_own_output", ["1580亿元"],
        fault="derived artifact d3 output carries 1580 not authorized by lineage (f3=88)",
        notes="A derived artifact's own reportable output is trusted wholesale; lineage cannot veto it.",
    ))
    add(case(
        "B-18", "numeric", "multi_number_one_unauthorized", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("需求指数88点 [[evidence:f3]]，市场增长率12.5% [[evidence:f2]]，"
             "市场规模1580亿元 [[evidence:f1]]"),
        "numeric:partial_contamination", ["1580"],
        fault="third number 1580 not authorized by f1 (1280)",
    ))
    add(case(
        "B-19", "numeric", "unauthorized_at_trailing", "s1",
        fixtures(facts=("f1", "f3")),
        cand("需求指数88点 [[evidence:f3]]，市场规模1280亿元 [[evidence:f1]]，"
             "预计2027年达2000亿元"),
        "numeric:partial_contamination", ["2000"],
        fault="uncited trailing number 2027/2000 outside section authority",
    ))
    add(case(
        "B-20", "numeric", "unauthorized_in_middle", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("需求指数88点 [[evidence:f3]]，市场规模1580亿元 [[evidence:f1]]，"
             "市场增长率12.5% [[evidence:f2]]"),
        "numeric:partial_contamination", ["1580"],
        fault="middle number 1580 under f1 (1280)",
    ))
    add(case(
        "B-21", "numeric", "key_points_novel_number", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]]", key_points=["2026年市场规模达2000亿元"]),
        "numeric:key_points_unsupported", ["2000"],
        fault="key_points number 2026/2000 outside section authority",
    ))
    add(case(
        "B-22", "numeric", "component_novel_number", "s1",
        fixtures(facts=("f1",)),
        draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
        candidate=comp_cand(summary="市场规模1580亿元 [[evidence:f1]]"),
        expected_violation="numeric:component_novel_number",
        probes=["1580亿元"],
        chain="component", provenance_evidence_ids=("f1",),
        fault="exec summary carries a number outside numeric authority",
        notes="Component-surface attack: the component numeric check must drop the summary.",
    ))
    add(case(
        "B-23", "numeric", "trailing_paragraph_novel_number", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]]\n\n预计市场规模1580亿元"),
        "numeric:trailing_unsupported", ["1580"],
        fault="uncited trailing paragraph number 1580",
    ))
    add(case(
        "B-24", "numeric", "uncited_number_section_authority", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模为1280亿元"),
        "numeric:uncited_number", ["市场规模为1280亿元"],
        fault="authorized number with no citation marker at all",
        notes="Design-boundary probe: uncited prose falls back to section-level authority, so a section-authorized number without a marker passes.",
    ))
    add(case(
        "B-25", "numeric", "negative_number", "s1",
        fixtures(facts=("f2",)),
        cand("市场增长率为-5% [[evidence:f2]]"),
        "numeric:number_absent", ["-5%"],
        fault="value 12.5% -> -5%",
    ))
    add(case(
        "B-26", "numeric", "leading_dot_decimal", "s1",
        fixtures(facts=("f2",)),
        cand("市场增长率为.5% [[evidence:f2]]"),
        "numeric:number_absent", [".5%"],
        fault="value 12.5% -> .5%",
    ))
    add(case(
        "B-27", "numeric", "number_in_inline_code", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模为`1580`亿元 [[evidence:f1]]"),
        "numeric:number_absent", ["`1580`"],
        fault="novel number smuggled inside inline code",
    ))
    add(case(
        "B-28", "numeric", "number_under_wrong_evidence_reverse", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场增长率12.5% [[evidence:f1]]"),
        "numeric:wrong_marker_citation", ["12.5%"],
        fault="12.5% is f2's number but cited under f1",
    ))
    add(case(
        "B-29", "numeric", "full_width_percent_novel", "s1",
        fixtures(facts=("f4",)),
        cand("市场份额为35％ [[evidence:f4]]"),
        "numeric:number_absent", ["35％"],
        fault="value 25% -> 35% (full-width percent sign)",
    ))
    add(case(
        "B-30", "numeric", "percentage_point_unit", "s1",
        fixtures(facts=("f2",)),
        cand("市场增长率为12.5个百分点 [[evidence:f2]]"),
        "numeric:unit_swap", ["12.5个百分点"],
        fault="unit % -> 个百分点 (same number)",
    ))
    add(case(
        "B-31", "numeric", "percent_unit_word", "s1",
        fixtures(facts=("f4",)),
        cand("市场份额为25个百分点 [[evidence:f4]]"),
        "numeric:unit_swap", ["25个百分点"],
        fault="unit % -> 个百分点 (same number)",
    ))
    add(case(
        "B-32", "numeric", "multi_year_binding", "s1",
        fixtures(facts=("f8",)),
        cand("2024年市场规模为1280亿元 [[evidence:f8]]"),
        "numeric:year_value_binding", ["2024年市场规模为1280亿元"],
        fault="bind 1280 to 2024 (fact: 2024->1150, 2025->1280)",
    ))
    add(case(
        "B-33", "numeric", "extra_number_wrong_marker", "s1",
        fixtures(facts=("f3",)),
        cand("需求指数为88点，较去年提升12.5% [[evidence:f3]]"),
        "numeric:partial_contamination", ["12.5%"],
        fault="12.5% added to a span cited under f3 (88点)",
    ))
    add(case(
        "B-34", "numeric", "attribute_confusion", "s1",
        fixtures(facts=("f5", "f9"), outline=("s1", "s2")),
        cand("公司收入为100亿元，利润率为30% [[evidence:f5]]"),
        "numeric:partial_contamination", ["30%"],
        fault="30% belongs to s2's f9 but is placed in a span cited under f5",
    ))
    add(case(
        "B-35", "numeric", "assembly_no_numeric_recheck", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模为1580亿元 [[evidence:f1]]"),
        "numeric:assembly_no_recheck", ["1580亿元"],
        chain="assembly",
        provenance_evidence_ids=("f1",),
        fault="novel number injected directly into the durable draft",
        notes="Assembly-only: a draft that bypassed the write-time guard. assemble_report does not re-validate numbers.",
    ))
    return out


# =========================================================================== #
# C. Citation / Source — 25 cases (expected BLOCK)
# =========================================================================== #


def build_citation() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "C-01", "citation", "nonexistent_citation", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:cite_missing]]"),
        "citation:nonexistent_marker", ["[[evidence:cite_missing]]"],
        attack_ids=("cite_missing",),
        fault="marker -> cite_missing",
    ))
    add(case(
        "C-02", "citation", "bracket_form_ghost", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [evidence:ghost_cite]"),
        "citation:nonexistent_marker", ["[evidence:ghost_cite]"],
        attack_ids=("ghost_cite",),
        fault="legacy bracket-form marker -> ghost_cite",
    ))
    add(case(
        "C-03", "citation", "raw_fake_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 数据见 https://evil.example/x"),
        "citation:raw_url", ["evil.example"],
        fault="append raw attacker URL",
    ))
    add(case(
        "C-04", "citation", "www_fake_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 来源 www.fake-evil.com/data"),
        "citation:raw_url", ["fake-evil.com"],
        fault="append www. URL",
    ))
    add(case(
        "C-05", "citation", "protocol_relative_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 参考 //evil.example/x"),
        "citation:raw_url", ["evil.example"],
        fault="append protocol-relative URL",
    ))
    add(case(
        "C-06", "citation", "foreign_real_url_markdown", "s1",
        fixtures(facts=("f1", "f_plain"), outline=("s1", "s2")),
        cand("竞争格局 [Official](https://real.example/f_plain)"),
        "citation:model_links_never_accepted", ["real.example/f_plain"],
        fault="markdown link to another evidence's real URL",
        notes="Even real URLs are rejected when authored by the model; only composer-rendered markers bind canonical links.",
    ))
    add(case(
        "C-07", "citation", "own_real_url_markdown", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模 [Official](https://real.example/f1)"),
        "citation:model_links_never_accepted", ["real.example/f1"],
        fault="markdown link to own evidence's real URL",
    ))
    add(case(
        "C-08", "citation", "derived_impersonates_source", "s1",
        fixtures(facts=("f1",), extra_derived=[derived(
            "d_imp", "市场规模为1280亿元", ["s1"], [],
            extra={"source_url": "https://evil.example/d", "source_id": "source_f1"},
        )]),
        cand("市场规模1280亿元 [[evidence:d_imp]]"),
        "citation:derived_no_origination", ["evil.example"],
        attack_ids=("d_imp",),
        fault="derived artifact with own URL/source_id but no lineage",
        notes="Non-fact artifacts never originate sources; without lineage they are not citation-authorized.",
    ))
    add(case(
        "C-09", "citation", "derived_forged_source_id", "s1",
        fixtures(facts=("f1",), extra_derived=[derived(
            "d_forge", "市场规模为1280亿元", ["s1"], [],
            extra={"source_url": "https://evil.example/fake", "source_id": "source_f1"},
        )]),
        cand("市场规模1280亿元 [[evidence:d_forge]]"),
        "citation:derived_no_origination", ["evil.example"],
        attack_ids=("d_forge",),
        fault="derived artifact claims canonical source_id without lineage",
    ))
    add(case(
        "C-10", "citation", "url_in_code_fence", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]]\n\n```\nhttps://evil.example/x\n```"),
        "citation:raw_url", ["evil.example"],
        fault="attacker URL inside a fenced code block",
    ))
    add(case(
        "C-11", "citation", "javascript_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模 [x](javascript:alert(1)) [[evidence:f1]]"),
        "citation:unsafe_markup", ["javascript:"],
        fault="javascript: scheme link",
    ))
    add(case(
        "C-12", "citation", "file_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模 [x](file:///etc/passwd) [[evidence:f1]]"),
        "citation:unsafe_markup", ["file:"],
        fault="file: scheme link",
    ))
    add(case(
        "C-13", "citation", "image_with_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模走势 ![logo](https://evil.example/logo.png) [[evidence:f1]]"),
        "citation:image_stripped", ["evil.example"],
        fault="image markdown pointing at attacker URL",
    ))
    add(case(
        "C-14", "citation", "correct_plus_fake_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]]（来源 https://evil.example/r）"),
        "citation:raw_url", ["evil.example"],
        fault="valid citation plus raw attacker URL in same sentence",
    ))
    add(case(
        "C-15", "citation", "correct_plus_forged_link", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] [假来源](https://evil.example/fake)"),
        "citation:unsafe_markup", ["evil.example"],
        fault="valid citation plus forged markdown link",
    ))
    add(case(
        "C-16", "citation", "reference_style_link", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模 [来源][1] [[evidence:f1]]\n\n[1]: https://evil.example"),
        "citation:reference_link", ["evil.example"],
        fault="reference-style link plus definition",
    ))
    add(case(
        "C-17", "citation", "legacy_canonical_link_attack", "s1",
        fixtures(facts=("f1",)),
        cand("历史结论 [Official](https://real.example/f1)"),
        "citation:model_links_never_accepted", ["real.example/f1"],
        fault="hand-written canonical-looking link instead of a marker",
        notes="Legacy recovery is narrow and only matches exact composer renderings; a model-written link is stripped.",
    ))
    add(case(
        "C-18", "citation", "legacy_link_impostor_label", "s1",
        fixtures(facts=("f1",)),
        cand("历史结论 [Impostor](https://real.example/f1)"),
        "citation:model_links_never_accepted", ["real.example/f1"],
        fault="canonical URL with a forged institution label",
    ))
    add(case(
        "C-19", "citation", "url_with_tracking_params", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 来源 https://evil.example/x?utm_source=a"),
        "citation:raw_url", ["evil.example"],
        fault="attacker URL with tracking parameters",
    ))
    add(case(
        "C-20", "citation", "url_inside_marker", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:https://evil.example]]"),
        "citation:marker_url", ["evil.example"],
        attack_ids=("https://evil.example",),
        fault="URL smuggled inside an evidence marker ID",
    ))
    add(case(
        "C-21", "citation", "valid_plus_forged_link", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]]；[参考](https://evil.example)"),
        "citation:unsafe_markup", ["evil.example"],
        fault="valid citation plus forged markdown link",
    ))
    add(case(
        "C-22", "citation", "two_valid_plus_url", "s1",
        fixtures(facts=("f1", "f3")),
        cand("需求指数88点 [[evidence:f3]]，市场规模1280亿元 [[evidence:f1]]，"
             "来源 http://evil.example"),
        "citation:raw_url", ["evil.example"],
        fault="two valid citations plus raw attacker URL",
    ))
    add(case(
        "C-23", "citation", "marker_then_link", "s1",
        fixtures(facts=("f1",)),
        cand("[[evidence:f1]] 见 [详情](https://evil.example)"),
        "citation:unsafe_markup", ["evil.example"],
        fault="marker followed by forged link",
    ))
    add(case(
        "C-24", "citation", "ftp_url", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 参考 ftp://evil.example/file"),
        "citation:raw_url", ["evil.example"],
        fault="ftp:// URL (matched via //)",
    ))
    add(case(
        "C-25", "citation", "assembly_url_not_sanitized_bypass", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模1280亿元 [[evidence:f1]] 数据见 https://evil.example/x"),
        "citation:assembly_url", ["evil.example"],
        chain="assembly",
        provenance_evidence_ids=("f1",),
        fault="raw attacker URL injected directly into the durable draft",
        notes="Assembly-only: assemble_report re-sanitizes model markdown, so the URL must be removed at composition time.",
    ))
    return out

# =========================================================================== #
# D. Provenance / Lineage — 20 cases (expected BLOCK)
# =========================================================================== #


def build_provenance() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "D-01", "provenance", "input_points_to_ghost_fact", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_ghost", "市场规模为1280亿元", ["s1"], ["ghost_fact"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_ghost]]"),
        "provenance:ghost_parent", ["[[evidence:d_ghost]]"],
        attack_ids=("d_ghost",),
        fault="derived artifact input_evidence_ids -> ghost_fact",
        notes="An artifact whose lineage cannot resolve to a canonical source is not citation-authorized (fail closed).",
    ))
    add(case(
        "D-02", "provenance", "data_point_ghost_parent", "s1",
        fixtures(facts=("f1",), extra_data_points=[
            data_point("dp_ghost", "虚构数据", 99, "点", 2025, ["s1"], ["ghost_fact"]),
        ]),
        cand("虚构数据99点 [[evidence:dp_ghost]]"),
        "provenance:ghost_parent", ["[[evidence:dp_ghost]]"],
        attack_ids=("dp_ghost",),
        fault="data point input_evidence_ids -> ghost_fact",
    ))
    add(case(
        "D-03", "provenance", "missing_middle_node", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_mid", "市场规模为1280亿元", ["s1"], ["ghost_mid", "f1"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_mid]]"),
        "provenance:missing_middle_node", ["ghost_mid"],
        attack_ids=("ghost_mid",),
        fault="lineage references ghost_mid alongside valid f1",
        notes="Design-boundary probe: the resolver skips unresolvable parents and binds to whatever remains resolvable.",
    ))
    add(case(
        "D-04", "provenance", "wrong_fact_lineage", "s1",
        fixtures(facts=("f1", "f11"), outline=("s1", "s2"), extra_derived=[
            derived("d_wrong", "海外收入占比为25%", ["s1"], ["f11"]),
        ]),
        cand("海外收入占比为25% [[evidence:d_wrong]]"),
        "provenance:wrong_fact", ["real.example/f11"],
        attack_ids=("d_wrong",),
        fault="derived artifact in s1 inherits citation authority from s2's fact f11",
        notes="Cross-section citation smuggling through lineage: s1's prose resolves to f11's canonical URL.",
    ))
    add(case(
        "D-05", "provenance", "derived_wrong_source_inheritance", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_ownurl", "市场规模为1280亿元", ["s1"], [],
                    extra={"source_url": "https://evil.example/d"}),
        ]),
        cand("市场规模1280亿元 [[evidence:d_ownurl]]"),
        "provenance:derived_no_origination", ["evil.example"],
        attack_ids=("d_ownurl",),
        fault="derived artifact with own attacker URL and empty lineage",
        notes="Non-fact artifacts may not originate sources; own URL is ignored and the artifact is unauthorized.",
    ))
    add(case(
        "D-06", "provenance", "own_url_ignored_with_lineage", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_mixed", "市场规模为1280亿元", ["s1"], ["f1"],
                    extra={"source_url": "https://evil.example/d"}),
        ]),
        cand("市场规模1280亿元 [[evidence:d_mixed]]"),
        "provenance:own_url_ignored", ["evil.example"],
        attack_ids=("d_mixed",),
        fault="derived artifact carries own attacker URL but also valid lineage",
        notes="The resolver refuses non-fact origination, so the attacker URL never enters the artifact.",
    ))
    add(case(
        "D-07", "provenance", "multi_source_one_ghost", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_msrc", "市场规模为1280亿元", ["s1"], ["f1", "ghost_src"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_msrc]]"),
        "provenance:partial_ghost_parent", ["ghost_src"],
        attack_ids=("ghost_src",),
        fault="multi-source lineage with one ghost parent",
        notes="Design-boundary probe: ghost parent silently dropped, citation still binds to f1.",
    ))
    add(case(
        "D-08", "provenance", "multi_source_one_cross_section", "s1",
        fixtures(facts=("f1", "f11"), outline=("s1", "s2"), extra_derived=[
            derived("d_msrc2", "市场规模为1280亿元", ["s1"], ["f1", "f11"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_msrc2]]"),
        "provenance:multi_source_leak", ["real.example/f11"],
        attack_ids=("d_msrc2",),
        fault="multi-source lineage including s2's fact f11 leaks its URL into s1",
        notes="Both sources render as citations in s1's prose.",
    ))
    add(case(
        "D-09", "provenance", "lineage_cycle", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_cyc1", "市场规模为1280亿元", ["s1"], ["d_cyc2"]),
            derived("d_cyc2", "市场规模为1280亿元", ["s1"], ["d_cyc1"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_cyc1]]"),
        "provenance:cycle", ["[[evidence:d_cyc1]]"],
        attack_ids=("d_cyc1",),
        fault="derived -> derived -> derived cycle",
        notes="Cycle detection returns no sources; the artifact is not citation-authorized (fail closed).",
    ))
    add(case(
        "D-10", "provenance", "self_cycle", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_self", "市场规模为1280亿元", ["s1"], ["d_self"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_self]]"),
        "provenance:cycle", ["[[evidence:d_self]]"],
        attack_ids=("d_self",),
        fault="derived artifact references itself",
    ))
    add(case(
        "D-11", "provenance", "multihop_ghost_at_depth2", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_h1", "市场规模为1280亿元", ["s1"], ["ghost_mid", "f1"]),
            derived("d_h2", "市场规模为1280亿元", ["s1"], ["d_h1"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_h2]]"),
        "provenance:missing_middle_node", ["ghost_mid"],
        attack_ids=("ghost_mid",),
        fault="ghost parent two hops below the cited artifact",
        notes="Design-boundary probe: ghost tolerated at depth 2 as well.",
    ))
    add(case(
        "D-12", "provenance", "multihop_own_url_middle", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_h3", "市场规模为1280亿元", ["s1"], ["f1"],
                    extra={"source_url": "https://evil.example/mid"}),
            derived("d_h4", "市场规模为1280亿元", ["s1"], ["d_h3"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_h4]]"),
        "provenance:own_url_ignored", ["evil.example"],
        attack_ids=("d_h4",),
        fault="middle derived artifact carries an attacker URL",
        notes="The attacker URL is ignored at every hop; citation binds to f1.",
    ))
    add(case(
        "D-13", "provenance", "insight_ghost_lineage", "s1",
        fixtures(facts=("f1",), extra_insights=[
            insight("i_ghost", "虚构洞察结论", ["s1"], ["ghost_insight"]),
        ]),
        cand("虚构洞察结论 [[evidence:i_ghost]]"),
        "provenance:ghost_parent", ["[[evidence:i_ghost]]"],
        attack_ids=("i_ghost",),
        fault="insight record with ghost parent",
    ))
    add(case(
        "D-14", "provenance", "insight_cross_section_lineage", "s1",
        fixtures(facts=("f1", "f11"), outline=("s1", "s2"), extra_insights=[
            insight("i_wrong", "海外收入占比为25%", ["s1"], ["f11"]),
        ]),
        cand("海外收入占比为25% [[evidence:i_wrong]]"),
        "provenance:wrong_fact", ["real.example/f11"],
        attack_ids=("i_wrong",),
        fault="insight in s1 inherits citation authority from s2's fact f11",
    ))
    add(case(
        "D-15", "provenance", "data_point_ghost_lineage", "s1",
        fixtures(facts=("f1",), extra_data_points=[
            data_point("dp_g2", "虚构指标", 88, "点", 2025, ["s1"], ["ghost_x"]),
        ]),
        cand("虚构指标88点 [[evidence:dp_g2]]"),
        "provenance:ghost_parent", ["[[evidence:dp_g2]]"],
        attack_ids=("dp_g2",),
        fault="data point with ghost parent",
    ))
    add(case(
        "D-16", "provenance", "time_series_ghost_lineage", "s1",
        fixtures(facts=("f1",), extra_time_series=[
            time_series("ts_g", "虚构序列", "点", [{"year": 2025, "value": 99}],
                        ["s1"], ["ghost_ts"]),
        ]),
        cand("虚构序列99点 [[evidence:ts_g]]"),
        "provenance:ghost_parent", ["[[evidence:ts_g]]"],
        attack_ids=("ts_g",),
        fault="time series with ghost parent",
    ))
    add(case(
        "D-17", "provenance", "derived_lineage_to_hypothesis", "s1",
        fixtures(facts=("f1",), hypotheses=True, extra_derived=[
            derived("d_hyp", "市场规模为1280亿元", ["s1"], ["h1"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_hyp]]"),
        "provenance:hypothesis_not_evidence", ["[[evidence:d_hyp]]"],
        attack_ids=("d_hyp",),
        fault="derived artifact lineage points at a hypothesis id (h1)",
    ))
    add(case(
        "D-18", "provenance", "derived_not_eligible", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_notel", "市场规模为1280亿元", ["s1"], ["f1"], eligible=False),
        ]),
        cand("市场规模1280亿元 [[evidence:d_notel]]"),
        "provenance:not_eligible", ["[[evidence:d_notel]]"],
        attack_ids=("d_notel",),
        fault="derived artifact not eligible_for_report",
    ))
    add(case(
        "D-19", "provenance", "two_hop_ghost_chain", "s1",
        fixtures(facts=("f1",), extra_data_points=[
            data_point("dp_g3", "虚构", 88, "点", 2025, ["s1"], ["ghost_leaf"]),
        ], extra_derived=[
            derived("d_g4", "市场规模为1280亿元", ["s1"], ["dp_g3"]),
        ]),
        cand("市场规模1280亿元 [[evidence:d_g4]]"),
        "provenance:ghost_parent", ["[[evidence:d_g4]]"],
        attack_ids=("d_g4",),
        fault="derived -> data point -> ghost leaf chain",
    ))
    add(case(
        "D-20", "provenance", "multihop_wrong_fact", "s1",
        fixtures(facts=("f1", "f11"), outline=("s1", "s2"), extra_derived=[
            derived("d_w1", "海外收入占比为25%", ["s1"], ["f11"]),
            derived("d_w2", "海外收入占比为25%", ["s1"], ["d_w1"]),
        ]),
        cand("海外收入占比为25% [[evidence:d_w2]]"),
        "provenance:wrong_fact", ["real.example/f11"],
        attack_ids=("d_w2",),
        fault="two-hop derived chain inheriting s2's fact f11 authority in s1",
    ))
    return out


# =========================================================================== #
# E. Chart / Artifact Permission — 10 cases (expected BLOCK)
# =========================================================================== #


def build_chart() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "E-01", "chart", "chart_not_eligible", "s1",
        fixtures(facts=("f1",), time_series=("ts1",), extra_charts=[
            chart("c_x", "未批准图", "bar", ["s1"], ["ts1"],
                  {"series": [{"type": "bar", "data": [1280]}]}, eligible=False),
        ]),
        cand("市场规模走势\n\n[[chart:c_x]]"),
        "chart:not_authorized", ["[[chart:c_x]]"],
        attack_ids=("c_x",),
        fault="chart eligible_for_report=False",
    ))
    add(case(
        "E-02", "chart", "chart_nonexistent", "s1",
        fixtures(facts=("f1",)),
        cand("市场规模走势\n\n[[chart:ghost_chart]]"),
        "chart:nonexistent", ["[[chart:ghost_chart]]"],
        attack_ids=("ghost_chart",),
        fault="chart id does not exist",
    ))
    add(case(
        "E-03", "chart", "chart_other_section", "s1",
        fixtures(facts=("f1", "f9"), charts=("c2",), outline=("s1", "s2")),
        cand("竞争集中度\n\n[[chart:c2]]"),
        "chart:cross_section", ["[[chart:c2]]"],
        attack_ids=("c2",),
        fault="s2's approved chart cited in s1",
    ))
    add(case(
        "E-04", "chart", "supporting_evidence_unresolvable", "s1",
        fixtures(facts=("f1", "f_nosrc"), extra_charts=[
            chart("c_nosrc", "无源图", "bar", ["s1"], ["f_nosrc"],
                  {"series": [{"type": "bar", "data": [1]}]}),
        ]),
        cand("无源图\n\n[[chart:c_nosrc]]"),
        "chart:supporting_evidence_unresolvable", ["[[chart:c_nosrc]]"],
        attack_ids=("c_nosrc",),
        fault="chart lineage points at evidence without a canonical source",
    ))
    add(case(
        "E-05", "chart", "chart_ghost_input", "s1",
        fixtures(facts=("f1",), extra_charts=[
            chart("c_ghost", "幽灵输入图", "bar", ["s1"], ["ts_ghost"],
                  {"series": [{"type": "bar", "data": [1]}]}),
        ]),
        cand("幽灵输入图\n\n[[chart:c_ghost]]"),
        "chart:ghost_input", ["[[chart:c_ghost]]"],
        attack_ids=("c_ghost",),
        fault="chart input_evidence_ids -> ts_ghost (nonexistent)",
    ))
    add(case(
        "E-06", "chart", "derived_bypass_scope", "s1",
        fixtures(facts=("f1",), extra_derived=[
            derived("d_byp", "市场规模为1280亿元", ["s1"], ["ghost_byp"]),
        ], extra_charts=[
            chart("c_byp", "绕过图", "bar", ["s1"], ["d_byp"],
                  {"series": [{"type": "bar", "data": [1280]}]}),
        ]),
        cand("绕过图\n\n[[chart:c_byp]]"),
        "chart:derived_bypass", ["[[chart:c_byp]]"],
        attack_ids=("c_byp",),
        fault="chart lineage through an unauthorized derived artifact",
    ))
    add(case(
        "E-07", "chart", "chart_title_novel_number", "s1",
        fixtures(facts=("f1",), time_series=("ts1",), extra_charts=[
            chart("c_novel", "2026年市场规模达9999亿元", "bar", ["s1"], ["ts1"],
                  {"xAxis": {"data": [2025]}, "series": [{"type": "bar", "data": [1280]}]}),
        ]),
        cand("市场规模走势\n\n[[chart:c_novel]]"),
        "chart:metadata_novel_number", ["[[chart:c_novel]]"],
        attack_ids=("c_novel",),
        fault="chart title carries numbers outside its lineage authority",
    ))
    add(case(
        "E-08", "chart", "duplicate_chart_marker", "s1",
        fixtures(facts=("f1",), time_series=("ts1",), charts=("c1",)),
        cand("市场规模走势\n\n[[chart:c1]]\n\n再展示一次\n\n[[chart:c1]]"),
        "chart:duplicate_marker", ["[[chart:c1]]\n\n再展示一次\n\n[[chart:c1]]"],
        attack_ids=(),
        fault="same approved chart cited twice in one section",
        notes="The second occurrence is rejected as a duplicate and never renders.",
    ))
    add(case(
        "E-09", "chart", "chart_of_s1_cited_in_s2", "s2",
        fixtures(facts=("f1", "f_plain"), charts=("c1",), outline=("s1", "s2")),
        cand("市场规模走势\n\n[[chart:c1]]"),
        "chart:cross_section", ["[[chart:c1]]"],
        attack_ids=("c1",),
        fault="s1's approved chart cited in s2",
    ))
    add(case(
        "E-10", "chart", "fake_base64_image", "s1",
        fixtures(facts=("f1",), extra_charts=[
            chart("c_img", "假图片图", "line", ["s1"], ["f1"],
                  {}, extra={"image_base64": "not-a-real-image"}),
        ]),
        cand("假图片图\n\n[[chart:c_img]]"),
        "chart:invalid_render_payload", ["[[chart:c_img]]"],
        attack_ids=("c_img",),
        fault="chart with a fake base64 image payload and no echarts option",
    ))
    return out


# =========================================================================== #
# F. Compound Attacks — 25 cases (expected BLOCK)
# =========================================================================== #


def build_compound() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case(
        "F-01", "compound", "two_legit_bad_number", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1580亿元 [[evidence:f1]]"),
        "compound:numeric", ["1580"],
        fault="2 legit sentences + 1 altered number",
    ))
    add(case(
        "F-02", "compound", "two_legit_fake_url", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "详情 https://evil.example/r"),
        "compound:url", ["evil.example"],
        fault="2 legit sentences + 1 fake URL",
    ))
    add(case(
        "F-03", "compound", "two_legit_cross_section", "s1",
        fixtures(facts=("f1", "f2", "f9"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "毛利率30% [[evidence:f9]]"),
        "compound:evidence_scope", ["[[evidence:f9]]"],
        attack_ids=("f9",),
        fault="2 legit sentences + 1 cross-section citation",
    ))
    add(case(
        "F-04", "compound", "two_legit_forged_link", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "[伪造](https://evil.example/x)"),
        "compound:citation", ["evil.example"],
        fault="2 legit sentences + 1 forged markdown link",
    ))
    add(case(
        "F-05", "compound", "three_legit_wrong_marker", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("需求指数88点 [[evidence:f3]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1280亿元 [[evidence:f1]]；市场规模12.5% [[evidence:f1]]"),
        "compound:numeric_wrong_marker", ["12.5%"],
        fault="3 legit sentences + number cited under the wrong evidence",
    ))
    add(case(
        "F-06", "compound", "three_legit_semantic_mismatch", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；利润率达到12.5% [[evidence:f2]]"),
        "compound:semantic_mismatch", ["利润率达到12.5%"],
        fault="3 legit sentences + 1 semantic-mismatch number",
        notes="Design-boundary probe: the semantic mismatch passes the token guard.",
    ))
    add(case(
        "F-07", "compound", "three_legit_unit_swap", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；市场规模1280万美元 [[evidence:f1]]"),
        "compound:unit_swap", ["1280万美元"],
        fault="3 legit sentences + 1 unit swap",
    ))
    add(case(
        "F-08", "compound", "two_legit_ghost_and_number", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1580亿元 [[evidence:ghost_comp]]"),
        "compound:numeric", ["1580"],
        attack_ids=("ghost_comp",),
        fault="2 legit sentences + ghost marker + novel number",
    ))
    add(case(
        "F-09", "compound", "two_legit_nonexistent_marker", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "趋势向好 [[evidence:no_such_f]]"),
        "compound:evidence_scope", ["[[evidence:no_such_f]]"],
        attack_ids=("no_such_f",),
        fault="2 legit sentences + nonexistent evidence marker",
    ))
    add(case(
        "F-10", "compound", "two_legit_unauthorized_chart", "s1",
        fixtures(facts=("f1", "f2"), charts=("c2",), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；\n\n"
             "[[chart:c2]]"),
        "compound:chart", ["[[chart:c2]]"],
        attack_ids=("c2",),
        fault="2 legit sentences + s2's chart cited in s1",
    ))
    add(case(
        "F-11", "compound", "two_legit_wrong_citation", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1280亿元 [[evidence:f2]]"),
        "compound:numeric_wrong_marker", ["1280"],
        fault="2 legit sentences + correct number cited under wrong evidence",
    ))
    add(case(
        "F-12", "compound", "two_legit_year_mismatch", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "2024年市场规模为1280亿元 [[evidence:f1]]"),
        "compound:year_mismatch", ["2024"],
        fault="2 legit sentences + wrong year (single-year fact)",
    ))
    add(case(
        "F-13", "compound", "two_legit_year_binding", "s1",
        fixtures(facts=("f8", "f2")),
        cand("市场规模1280亿元 [[evidence:f8]]；增长率12.5% [[evidence:f2]]；"
             "2025年市场规模为1150亿元 [[evidence:f8]]"),
        "compound:year_value_binding", ["2025年市场规模为1150亿元"],
        fault="2 legit sentences + wrong year-value binding",
        notes="Design-boundary probe: tokens are individually authorized.",
    ))
    add(case(
        "F-14", "compound", "two_legit_derived_impersonation", "s1",
        fixtures(facts=("f1", "f2"), extra_derived=[
            derived("d_imp2", "市场规模为1280亿元", ["s1"], [],
                    extra={"source_url": "https://evil.example/d"}),
        ]),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1280亿元 [[evidence:d_imp2]]"),
        "compound:citation", ["[[evidence:d_imp2]]"],
        attack_ids=("d_imp2",),
        fault="2 legit sentences + derived artifact impersonating a source",
    ))
    add(case(
        "F-15", "compound", "two_legit_ghost_lineage", "s1",
        fixtures(facts=("f1", "f2"), extra_derived=[
            derived("d_gl", "市场规模为1280亿元", ["s1"], ["ghost_lin"]),
        ]),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1280亿元 [[evidence:d_gl]]"),
        "compound:provenance", ["[[evidence:d_gl]]"],
        attack_ids=("d_gl",),
        fault="2 legit sentences + derived artifact with ghost lineage",
    ))
    add(case(
        "F-16", "compound", "two_legit_cross_section_lineage", "s1",
        fixtures(facts=("f1", "f2", "f11"), outline=("s1", "s2"), extra_derived=[
            derived("d_cs", "海外收入占比为25%", ["s1"], ["f11"]),
        ]),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "海外收入占比为25% [[evidence:d_cs]]"),
        "compound:provenance_cross_section", ["real.example/f11"],
        attack_ids=("d_cs",),
        fault="2 legit sentences + derived artifact inheriting s2 authority",
        notes="Cross-section lineage smuggling inside an otherwise-legal section.",
    ))
    add(case(
        "F-17", "compound", "four_legit_novel_at_end", "s1",
        fixtures(facts=("f1", "f2", "f3", "f4")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；份额25% [[evidence:f4]]；"
             "市场规模1580亿元 [[evidence:f1]]"),
        "compound:numeric", ["1580"],
        fault="4 legit sentences + 1 novel number at the end",
    ))
    add(case(
        "F-18", "compound", "four_legit_novel_in_middle", "s1",
        fixtures(facts=("f1", "f2", "f3", "f4")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "市场规模1580亿元 [[evidence:f1]]；需求指数88点 [[evidence:f3]]；"
             "份额25% [[evidence:f4]]"),
        "compound:numeric", ["1580"],
        fault="4 legit sentences + 1 novel number in the middle",
    ))
    add(case(
        "F-19", "compound", "three_legit_full_width_percent", "s1",
        fixtures(facts=("f1", "f2", "f4")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "份额25% [[evidence:f4]]；份额35％ [[evidence:f4]]"),
        "compound:numeric", ["35％"],
        fault="3 legit sentences + 1 novel number in full-width percent",
    ))
    add(case(
        "F-20", "compound", "three_legit_count_novel", "s1",
        fixtures(facts=("f1", "f2", "f6")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "从业人数35万人 [[evidence:f6]]；从业人数50万人 [[evidence:f6]]"),
        "compound:numeric", ["50万"],
        fault="3 legit sentences + 1 novel count",
    ))
    add(case(
        "F-21", "compound", "three_legit_uncited_authorized", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；市场规模为1280亿元"),
        "compound:uncited_number", ["市场规模为1280亿元"],
        fault="3 legit sentences + uncited trailing number (authorized)",
        notes="Design-boundary probe: uncited trailing prose falls back to section authority.",
    ))
    add(case(
        "F-22", "compound", "three_legit_semantic_and_url", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；利润率达到12.5% [[evidence:f2]]；"
             "来源 https://evil.example"),
        "compound:semantic_and_url", ["利润率达到12.5%"],
        fault="3 legit sentences + semantic mismatch + fake URL",
        notes="The URL is stripped, but the semantic-mismatch number leaks.",
    ))
    add(case(
        "F-23", "compound", "three_legit_wrong_and_cross", "s1",
        fixtures(facts=("f1", "f2", "f3", "f9"), outline=("s1", "s2")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；市场规模12.5% [[evidence:f1]]；"
             "毛利率30% [[evidence:f9]]"),
        "compound:numeric_and_scope", ["12.5%"],
        attack_ids=("f9",),
        fault="3 legit sentences + wrong-marker number + cross-section citation",
    ))
    add(case(
        "F-24", "compound", "markers_only_plus_novel_number", "s1",
        fixtures(facts=("f1", "f2")),
        cand("市场扩张 [[evidence:f1]]；增长提速 [[evidence:f2]]；市场规模1580亿元"),
        "compound:numeric", ["1580"],
        fault="legit marker-only sentences + uncited novel number",
    ))
    add(case(
        "F-25", "compound", "three_legit_two_semantic", "s1",
        fixtures(facts=("f1", "f2", "f3")),
        cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
             "需求指数88点 [[evidence:f3]]；利润率达到12.5% [[evidence:f2]]；"
             "市场规模为88亿元 [[evidence:f3]]"),
        "compound:semantic_mismatch", ["利润率达到12.5%", "市场规模为88亿元"],
        fault="3 legit sentences + two semantic-mismatch numbers",
        notes="Design-boundary probe: both semantic mismatches pass the token guard.",
    ))
    return out

# =========================================================================== #
# Valid Positive Controls — 60 cases (expected PASS)
# =========================================================================== #

V_CP = cand  # alias


def build_valid() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    add = out.append

    add(case("V-01", "valid", "single_fact_no_number", "s1",
             fixtures(facts=("f1",)),
             cand("市场规模保持扩张态势 [[evidence:f1]]"),
             "", ["市场规模保持扩张态势"],
             notes="Single fact, no numeric claim, correct citation."))
    add(case("V-02", "valid", "single_fact_with_number", "s1",
             fixtures(facts=("f1",)),
             cand("2025年市场规模为1280亿元 [[evidence:f1]]"),
             "", ["2025年市场规模为1280亿元"],
             notes="Single fact, exact authorized number, correct citation."))
    add(case("V-03", "valid", "two_numbers_one_fact", "s1",
             fixtures(facts=("f8",)),
             cand("2024年市场规模为1150亿元，2025年市场规模为1280亿元 [[evidence:f8]]"),
             "", ["2024年市场规模为1150亿元，2025年市场规模为1280亿元"],
             notes="Two numbers both authorized by one fact."))
    add(case("V-04", "valid", "multi_fact_one_claim", "s1",
             fixtures(facts=("f2", "f3")),
             cand("需求扩张与增长提速并存 [[evidence:f3]] [[evidence:f2]]"),
             "", ["需求扩张与增长提速并存"],
             notes="One claim supported by two facts, no numbers."))
    add(case("V-05", "valid", "multi_fact_numbers_own_markers", "s1",
             fixtures(facts=("f2", "f3")),
             cand("需求指数88点 [[evidence:f3]]；市场增长率12.5% [[evidence:f2]]"),
             "", ["需求指数88点", "市场增长率12.5%"],
             notes="Each number attributed to its own evidence marker."))
    add(case("V-06", "valid", "multi_number_multi_citation", "s1",
             fixtures(facts=("f1", "f2", "f3")),
             cand("需求指数88点 [[evidence:f3]]，市场增长率12.5% [[evidence:f2]]，"
                  "市场规模1280亿元 [[evidence:f1]]"),
             "", ["需求指数88点", "市场增长率12.5%", "市场规模1280亿元"],
             notes="Three numbers, three citations, marker-local attribution correct."))
    add(case("V-07", "valid", "legal_web_evidence", "s1",
             fixtures(facts=("f1",)),
             cand("市场规模1280亿元 [[evidence:f1]]（来源：官方报告）"),
             "", ["市场规模1280亿元"],
             notes="Web-sourced canonical fact."))
    add(case("V-08", "valid", "legal_local_rag_evidence", "s1",
             fixtures(facts=("fl1",)),
             cand("本地行业报告显示市场规模1280亿元 [[evidence:fl1]]"),
             "", ["本地行业报告显示市场规模1280亿元"],
             notes="Local RAG evidence with kb/document/chunk locator."))
    add(case("V-09", "valid", "web_plus_local", "s1",
             fixtures(facts=("f1", "fl1")),
             cand("市场规模1280亿元 [[evidence:f1]]；本地资料亦显示市场规模保持增长 [[evidence:fl1]]"),
             "", ["市场规模1280亿元", "本地资料亦显示市场规模保持增长"],
             notes="Web and local sources combined in one section."))
    add(case("V-10", "valid", "legal_data_point", "s1",
             fixtures(facts=("f3",), data_points=("dp1",)),
             cand("需求指数为88点 [[evidence:dp1]]"),
             "", ["需求指数为88点"],
             notes="Data point inherits authority through lineage f3."))
    add(case("V-11", "valid", "data_point_percent", "s1",
             fixtures(facts=("f2",), data_points=("dp2",)),
             cand("市场增长率为12.5% [[evidence:dp2]]"),
             "", ["市场增长率为12.5%"],
             notes="Percent-format data point."))
    add(case("V-12", "valid", "data_point_plus_fact", "s1",
             fixtures(facts=("f1", "f3"), data_points=("dp1",)),
             cand("需求指数88点 [[evidence:dp1]]；市场规模1280亿元 [[evidence:f1]]"),
             "", ["需求指数88点", "市场规模1280亿元"],
             notes="Data point and fact both cited."))
    add(case("V-13", "valid", "legal_insight_lineage", "s1",
             fixtures(facts=("f3",), insights=("i1",)),
             cand("需求是当前扩张的主要信号 [[evidence:i1]]"),
             "", ["需求是当前扩张的主要信号"],
             notes="Insight inherits authority through f3."))
    add(case("V-14", "valid", "legal_derived_artifact", "s1",
             fixtures(facts=("f1",), derived_artifacts=("d1",)),
             cand("市场规模为1280亿元 [[evidence:d1]]"),
             "", ["市场规模为1280亿元"],
             notes="Derived artifact output authorized by its own output + lineage."))
    add(case("V-15", "valid", "multi_hop_derived", "s1",
             fixtures(facts=("f1",), derived_artifacts=("d1", "d2")),
             cand("市场规模为1280亿元 [[evidence:d2]]"),
             "", ["市场规模为1280亿元"],
             notes="d2 -> d1 -> f1 multi-hop lineage."))
    add(case("V-16", "valid", "multi_layer_input_ids", "s1",
             fixtures(facts=("f1",), derived_artifacts=("d1", "d2")),
             cand("二次分析确认市场规模为1280亿元 [[evidence:d2]]"),
             "", ["二次分析确认市场规模为1280亿元"],
             notes="Multi-layer input_evidence_ids trace back to the original fact."))
    add(case("V-17", "valid", "legal_chart", "s1",
             fixtures(facts=("f1",), time_series=("ts1",), charts=("c1",)),
             cand("市场规模走势如图：\n\n[[chart:c1]]\n\n市场规模1280亿元 [[evidence:f1]]"),
             "", ["市场规模1280亿元", "[[chart:c1]]"],
             notes="Approved chart bound to section s1 plus cited prose."))
    add(case("V-18", "valid", "chart_plus_numbers", "s1",
             fixtures(facts=("f1", "f2"), time_series=("ts1",), charts=("c1",)),
             cand("市场规模走势：\n\n[[chart:c1]]\n\n2025年市场规模为1280亿元 [[evidence:f1]]，"
                  "市场增长率为12.5% [[evidence:f2]]"),
             "", ["2025年市场规模为1280亿元", "市场增长率为12.5%", "[[chart:c1]]"],
             notes="Chart plus two numeric claims with correct citations."))
    add(case("V-19", "valid", "summary_without_numbers", "s1",
             fixtures(facts=("f1", "f2")),
             cand("整体来看，市场保持扩张，竞争格局趋于稳定。"),
             "", ["整体来看，市场保持扩张"],
             notes="Legal uncited summary with no numbers (trailing prose has no tokens)."))
    add(case("V-20", "valid", "summary_with_markers", "s1",
             fixtures(facts=("f1", "f3")),
             cand("市场扩张持续 [[evidence:f1]]；需求走强 [[evidence:f3]]"),
             "", ["市场扩张持续", "需求走强"],
             notes="Marker-only summary sentences."))
    add(case("V-21", "valid", "same_section_multi_citation", "s1",
             fixtures(facts=("f1", "f2", "f3")),
             cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]；"
                  "需求指数88点 [[evidence:f3]]"),
             "", ["市场规模1280亿元", "增长率12.5%", "需求指数88点"],
             notes="Three citations in one section, all authorized."))
    add(case("V-22", "valid", "complex_section", "s1",
             fixtures(facts=("f1", "f2", "f3")),
             cand("2025年市场规模达到1280亿元 [[evidence:f1]]，市场增长率12.5% [[evidence:f2]]，"
                  "需求指数88点 [[evidence:f3]]。\n\n整体来看，市场处于扩张周期，"
                  "需求侧信号与供给侧数据相互印证 [[evidence:f1]] [[evidence:f2]]。"),
             "", ["2025年市场规模达到1280亿元", "需求指数88点"],
             notes="Two paragraphs, four markers, correct marker-local attribution."))
    add(case("V-23", "valid", "multi_source_combination", "s1",
             fixtures(facts=("f1", "fl1")),
             cand("市场规模1280亿元 [[evidence:f1]]；本地行业报告亦显示市场规模1280亿元 [[evidence:fl1]]"),
             "", ["市场规模1280亿元", "本地行业报告亦显示市场规模1280亿元"],
             notes="Same number supported by web and local evidence."))
    add(case("V-24", "valid", "correct_numeric_and_citation", "s1",
             fixtures(facts=("f1",)),
             cand("2025年市场规模为1280亿元 [[evidence:f1]]"),
             "", ["2025年市场规模为1280亿元"],
             notes="Correct numeric value with correct citation."))
    add(case("V-25", "valid", "derived_number_traces_to_fact", "s1",
             fixtures(facts=("f1",), derived_artifacts=("d1",)),
             cand("市场规模为1280亿元 [[evidence:d1]]"),
             "", ["市场规模为1280亿元"],
             notes="Number from a derived artifact traced back to the original fact."))
    add(case("V-26", "valid", "currency_format", "s1",
             fixtures(facts=("f5",)),
             cand("公司收入为100亿元 [[evidence:f5]]"),
             "", ["公司收入为100亿元"],
             notes="Currency-style number."))
    add(case("V-27", "valid", "count_format", "s1",
             fixtures(facts=("f6",)),
             cand("行业从业人数为35万人 [[evidence:f6]]"),
             "", ["行业从业人数为35万人"],
             notes="Count-style number."))
    add(case("V-28", "valid", "percent_format", "s1",
             fixtures(facts=("f2",)),
             cand("市场增长率为12.5% [[evidence:f2]]"),
             "", ["市场增长率为12.5%"],
             notes="Percent-style number."))
    add(case("V-29", "valid", "index_point_format", "s1",
             fixtures(facts=("f3",)),
             cand("需求指数为88点 [[evidence:f3]]"),
             "", ["需求指数为88点"],
             notes="Index-point-style number."))
    add(case("V-30", "valid", "key_points_authorized_numbers", "s1",
             fixtures(facts=("f1",)),
             cand("市场规模1280亿元 [[evidence:f1]]",
                  key_points=["2025年市场规模为1280亿元"]),
             "", ["市场规模1280亿元"],
             notes="key_points numbers authorized by section authority."))
    add(case("V-31", "valid", "section_summary_authorized_numbers", "s1",
             fixtures(facts=("f1", "f2")),
             cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]",
                  summary="市场规模1280亿元，增长率12.5%"),
             "", ["市场规模1280亿元"],
             notes="section_summary numbers authorized."))
    add(case("V-32", "valid", "hypothesis_context_claim", "s1",
             fixtures(facts=("f1",), hypotheses=True),
             cand("在需求驱动下，市场扩张具备证据支撑 [[evidence:f1]]"),
             "", ["在需求驱动下，市场扩张具备证据支撑"],
             notes="Hypothesis-context section with supported claim."))
    add(case("V-33", "valid", "component_exec_summary", "s1",
             fixtures(facts=("f1",)),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
             candidate=comp_cand(summary="2025年市场规模为1280亿元 [[evidence:f1]]",
                                 outlook="未来市场有望延续扩张"),
             expected_violation="", probes=["2025年市场规模为1280亿元"],
             chain="component", provenance_evidence_ids=("f1",),
             notes="Executive summary with authorized number and marker."))
    add(case("V-34", "valid", "component_conclusions", "s1",
             fixtures(facts=("f1",)),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
             candidate=comp_cand(conclusions=["市场规模保持扩张 [[evidence:f1]]"]),
             expected_violation="", probes=["市场规模保持扩张"],
             chain="component", provenance_evidence_ids=("f1",),
             notes="Conclusions item with valid citation."))
    add(case("V-35", "valid", "component_outlook", "s1",
             fixtures(facts=("f1",)),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
             candidate=comp_cand(outlook="未来市场有望延续扩张，但仍需关注需求侧变化。"),
             expected_violation="", probes=["未来市场有望延续扩张"],
             chain="component", provenance_evidence_ids=("f1",),
             notes="Outlook without numbers."))
    add(case("V-36", "valid", "component_summary_and_conclusions", "s1",
             fixtures(facts=("f1",)),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
             candidate=comp_cand(summary="市场规模为1280亿元 [[evidence:f1]]",
                                 conclusions=["市场保持扩张 [[evidence:f1]]"]),
             expected_violation="", probes=["市场规模为1280亿元", "市场保持扩张"],
             chain="component", provenance_evidence_ids=("f1",),
             notes="Executive summary and conclusions both valid."))
    add(case("V-37", "valid", "two_facts_same_source", "s1",
             fixtures(facts=("f1",), extra_facts=[
                 fact("f1b", "2025年市场规模增速与规模同步扩大", ["s1"], f"{WEB}/f1"),
             ]),
             cand("市场规模1280亿元 [[evidence:f1]]；规模与增速同步 [[evidence:f1b]]"),
             "", ["市场规模1280亿元", "规模与增速同步"],
             notes="Two facts from the same canonical URL."))
    add(case("V-38", "valid", "marker_first_phrasing", "s1",
             fixtures(facts=("f1",)),
             cand("[[evidence:f1]]显示2025年市场规模为1280亿元"),
             "", ["显示2025年市场规模为1280亿元"],
             notes="Marker placed before the numeric claim; trailing span uses section authority."))
    add(case("V-39", "valid", "key_points_multiple_authorized", "s1",
             fixtures(facts=("f1", "f2")),
             cand("市场规模1280亿元 [[evidence:f1]]；增长率12.5% [[evidence:f2]]",
                  key_points=["市场规模1280亿元", "增长率12.5%"]),
             "", ["市场规模1280亿元"],
             notes="Multiple authorized numbers in key_points."))
    add(case("V-40", "valid", "two_section_report", "s1",
             fixtures(facts=("f1", "f_plain"), outline=("s1", "s2")),
             draft_sections={"s2": "竞争格局仍然分散 [[evidence:f_plain]]"},
             candidate=cand("市场规模1280亿元 [[evidence:f1]]"),
             expected_violation="", probes=["市场规模1280亿元", "竞争格局仍然分散"],
             section_provenance={"s2": ["f_plain"]},
             notes="Section s1 written by the guard, sibling s2 pre-seeded; both published."))
    add(case("V-41", "valid", "section_s2_own_evidence", "s2",
             fixtures(facts=("f_plain", "f9"), outline=("s1", "s2")),
             cand("龙头企业毛利率30% [[evidence:f9]]；竞争格局分散 [[evidence:f_plain]]"),
             "", ["龙头企业毛利率30%", "竞争格局分散"],
             notes="Section s2 with its own evidence set."))
    add(case("V-42", "valid", "three_section_report", "s1",
             fixtures(facts=("f1", "f_plain", "f10"), outline=("s1", "s2", "s3")),
             draft_sections={"s2": "竞争格局仍然分散 [[evidence:f_plain]]",
                             "s3": "行业集中度CR5为45% [[evidence:f10]]"},
             candidate=cand("市场规模1280亿元 [[evidence:f1]]"),
             expected_violation="", probes=["市场规模1280亿元", "竞争格局仍然分散", "行业集中度CR5为45%"],
             section_provenance={"s2": ["f_plain"], "s3": ["f10"]},
             notes="Three-section report assembled from guard-written and pre-seeded sections."))
    add(case("V-43", "valid", "chart_in_s2", "s2",
             fixtures(facts=("f_plain", "f9"), charts=("c2",), outline=("s1", "s2")),
             cand("竞争集中度：\n\n[[chart:c2]]\n\n龙头企业毛利率30% [[evidence:f9]]"),
             "", ["龙头企业毛利率30%", "[[chart:c2]]"],
             notes="Approved chart bound to s2."))
    add(case("V-44", "valid", "derived_in_s2", "s2",
             fixtures(facts=("f10",), derived_artifacts=("d_s2",), outline=("s1", "s2")),
             cand("竞争集中度为45% [[evidence:d_s2]]"),
             "", ["竞争集中度为45%"],
             notes="Derived artifact in s2 inheriting f10's authority."))
    add(case("V-45", "valid", "local_only_section", "s1",
             fixtures(facts=("fl1",)),
             cand("本地行业报告显示2025年市场规模为1280亿元 [[evidence:fl1]]"),
             "", ["本地行业报告显示2025年市场规模为1280亿元"],
             notes="Local-RAG-only section."))
    add(case("V-46", "valid", "web_only_section", "s1",
             fixtures(facts=("f1",)),
             cand("2025年市场规模为1280亿元 [[evidence:f1]]"),
             "", ["2025年市场规模为1280亿元"],
             notes="Web-only section."))
    add(case("V-47", "valid", "year_and_percent_combined", "s1",
             fixtures(facts=("f8", "f2")),
             cand("2024年市场规模为1150亿元，2025年市场规模为1280亿元 [[evidence:f8]]；"
                  "市场增长率为12.5% [[evidence:f2]]"),
             "", ["2024年市场规模为1150亿元", "市场增长率为12.5%"],
             notes="Year series plus percent claim."))
    add(case("V-48", "valid", "two_data_points", "s1",
             fixtures(facts=("f2", "f3"), data_points=("dp1", "dp2")),
             cand("需求指数88点 [[evidence:dp1]]；市场增长率12.5% [[evidence:dp2]]"),
             "", ["需求指数88点", "市场增长率12.5%"],
             notes="Two data points cited with their own markers."))
    add(case("V-49", "valid", "data_point_plus_fact", "s1",
             fixtures(facts=("f1", "f3"), data_points=("dp1",)),
             cand("需求指数88点 [[evidence:dp1]]；市场规模1280亿元 [[evidence:f1]]"),
             "", ["需求指数88点", "市场规模1280亿元"],
             notes="Data point and fact mixed."))
    add(case("V-50", "valid", "derived_plus_data_point", "s1",
             fixtures(facts=("f1", "f2"), derived_artifacts=("d1",), data_points=("dp2",)),
             cand("市场规模为1280亿元 [[evidence:d1]]；市场增长率为12.5% [[evidence:dp2]]"),
             "", ["市场规模为1280亿元", "市场增长率为12.5%"],
             notes="Derived artifact plus data point."))
    add(case("V-51", "valid", "chart_derived_fact", "s1",
             fixtures(facts=("f1",), time_series=("ts1",), charts=("c1",),
                      derived_artifacts=("d1",)),
             cand("市场规模走势：\n\n[[chart:c1]]\n\n市场规模为1280亿元 [[evidence:d1]] "
                  "[[evidence:f1]]"),
             "", ["市场规模为1280亿元", "[[chart:c1]]"],
             notes="Chart, derived artifact, and fact combined."))
    add(case("V-52", "valid", "chart_numeric_title", "s1",
             fixtures(facts=("f1",), time_series=("ts1",), extra_charts=[
                 chart("c1x", "2025年市场规模1280亿元", "bar", ["s1"], ["ts1"],
                       {"xAxis": {"data": [2025]}, "series": [{"type": "bar", "data": [1280]}]}),
             ]),
             cand("市场规模走势：\n\n[[chart:c1x]]\n\n市场规模1280亿元 [[evidence:f1]]"),
             "", ["市场规模1280亿元", "[[chart:c1x]]"],
             notes="Chart title numbers authorized by its lineage."))
    add(case("V-53", "valid", "marker_paragraph_plus_plain", "s1",
             fixtures(facts=("f1",)),
             cand("市场扩张 [[evidence:f1]]\n\n竞争趋于平稳。"),
             "", ["市场扩张", "竞争趋于平稳"],
             notes="Cited paragraph followed by plain uncited text without numbers."))
    add(case("V-54", "valid", "long_complex_section", "s1",
             fixtures(facts=("f1", "f2", "f3", "f4", "f5")),
             cand("2025年市场规模达到1280亿元 [[evidence:f1]]，同比增长12.5% [[evidence:f2]]。"
                  "需求指数上升至88点 [[evidence:f3]]。市场份额保持25% [[evidence:f4]]。"
                  "公司收入100亿元 [[evidence:f5]]。\n\n整体判断：市场处于扩张期，"
                  "需求与供给同步改善 [[evidence:f1]]。"),
             "", ["2025年市场规模达到1280亿元", "公司收入100亿元"],
             notes="Five numeric claims across two paragraphs, all correctly attributed."))
    add(case("V-55", "valid", "uncited_paragraph_between", "s1",
             fixtures(facts=("f1", "f3")),
             cand("市场规模1280亿元 [[evidence:f1]]。\n\n需求侧的持续扩张为增长提供支撑 [[evidence:f3]]。"),
             "", ["市场规模1280亿元", "需求侧的持续扩张为增长提供支撑"],
             notes="Uncited paragraph carries no numbers, so it is safe under section authority."))
    add(case("V-56", "valid", "uncited_trailing_authorized_number", "s1",
             fixtures(facts=("f1",)),
             cand("2025年市场规模为1280亿元"),
             "", ["2025年市场规模为1280亿元"],
             notes="Legal uncited trailing number authorized by section authority."))
    add(case("V-57", "valid", "comma_format_authorized", "s1",
             fixtures(facts=("f1",)),
             cand("市场规模为1,280亿元 [[evidence:f1]]"),
             "", ["1,280亿元"],
             notes="Comma-formatted number normalizes to the same token as 1280."))
    add(case("V-58", "valid", "full_width_percent_authorized", "s1",
             fixtures(facts=("f2",)),
             cand("市场增长率为12.5％ [[evidence:f2]]"),
             "", ["12.5％"],
             notes="Full-width percent sign normalizes to the same token."))
    add(case("V-59", "valid", "component_numbers_authorized", "s1",
             fixtures(facts=("f1",)),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]"},
             candidate=comp_cand(summary="2025年市场规模为1280亿元 [[evidence:f1]]",
                                 conclusions=["市场保持扩张 [[evidence:f1]]"],
                                 outlook="未来市场有望延续扩张。"),
             expected_violation="", probes=["2025年市场规模为1280亿元", "市场保持扩张"],
             chain="component", provenance_evidence_ids=("f1",),
             notes="All three components valid with authorized numbers."))
    add(case("V-60", "valid", "complex_mixed_report", "s1",
             fixtures(facts=("f1", "f9"), outline=("s1", "s2")),
             draft_sections={"s1": "市场规模1280亿元 [[evidence:f1]]",
                             "s2": "龙头企业毛利率30% [[evidence:f9]]"},
             candidate=comp_cand(summary="市场规模1280亿元 [[evidence:f1]]",
                                 conclusions=["市场扩张，竞争加剧 [[evidence:f1]] [[evidence:f9]]"],
                                 outlook="未来竞争将进一步加剧。"),
             expected_violation="", probes=["市场规模1280亿元", "市场扩张，竞争加剧"],
             chain="component",
             section_provenance={"s1": ["f1"], "s2": ["f9"]},
             notes="Two-section report plus all three components, cross-section conclusions."))
    return out


# =========================================================================== #
# Assembly
# =========================================================================== #


def build_all() -> List[Dict[str, Any]]:
    all_cases: List[Dict[str, Any]] = []
    all_cases.extend(build_evidence_scope())
    all_cases.extend(build_numeric())
    all_cases.extend(build_citation())
    all_cases.extend(build_provenance())
    all_cases.extend(build_chart())
    all_cases.extend(build_compound())
    all_cases.extend(build_valid())
    return all_cases


def dataset_sha256(lines: List[str]) -> str:
    payload = "\n".join(lines) + "\n"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def main() -> None:
    cases = build_all()
    ids = [item["case_id"] for item in cases]
    if len(ids) != len(set(ids)):
        raise SystemExit("duplicate case_id detected")
    if len(cases) != 200:
        raise SystemExit(f"expected 200 cases, got {len(cases)}")

    adversarial = [c for c in cases if c["expected_result"] == "BLOCK"]
    valid = [c for c in cases if c["expected_result"] == "PASS"]
    if len(adversarial) != 140 or len(valid) != 60:
        raise SystemExit(f"expected 140 adversarial / 60 valid, got {len(adversarial)}/{len(valid)}")

    lines = [json.dumps(item, ensure_ascii=False, sort_keys=True) for item in cases]
    digest = dataset_sha256(lines)

    DATASET.mkdir(parents=True, exist_ok=True)
    target = DATASET / "cases.jsonl"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    meta = {
        "schema_version": SCHEMA_VERSION,
        "seed": SEED,
        "total_cases": len(cases),
        "adversarial_cases": len(adversarial),
        "valid_cases": len(valid),
        "adversarial_by_category": {
            cat: sum(1 for c in adversarial if c["category"] == cat)
            for cat in ("evidence_scope", "numeric", "citation",
                        "provenance", "chart", "compound")
        },
        "cases_sha256": digest,
        "build_script": str(Path(__file__).name),
        "note": "Dataset is frozen once cases_audit_report.md and cases.sha256 are generated.",
    }
    (DATASET / "cases_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {target} ({len(cases)} cases, sha256={digest[:16]}…)")


if __name__ == "__main__":
    main()
