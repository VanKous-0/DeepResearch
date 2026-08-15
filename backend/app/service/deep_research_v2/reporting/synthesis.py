"""Compact, deterministic synthesis of completed research artifacts."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, MutableMapping

from ..quality_pipeline import CitationResolver, SectionContextBuilder, evidence_id
from .figure_binding import (
    flatten_citation_evidence_ids,
    has_authorized_chart_data,
    has_valid_chart_render_config,
    related_sections_for_lineage,
)
from .models import (
    ResearchSynthesis,
    canonical_digest,
    mapping_list,
    safe_text,
    unique_strings,
)


_STATUS = {
    "supported": "SUPPORTED",
    "refuted": "REFUTED",
    "contested": "CONTESTED",
    "unverified": "UNVERIFIED",
}


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _citation_authorized_ids(state: Mapping[str, Any]) -> List[str]:
    resolver = CitationResolver(state)
    result: List[str] = []
    for field in ("facts", "data_points", "insight_records", "derived_artifacts"):
        for item in mapping_list(state.get(field, [])):
            item_id = evidence_id(item)
            if not item_id:
                continue
            if field == "derived_artifacts" and item.get("eligible_for_report") is not True:
                continue
            if resolver.sources_for_evidence(item):
                result.append(item_id)
    return list(dict.fromkeys(result))


def _compact_outline(state: Mapping[str, Any]) -> List[Dict[str, Any]]:
    result = []
    for section in mapping_list(state.get("outline", [])):
        section_id = str(section.get("id", "")).strip()
        if not section_id:
            continue
        result.append(
            {
                "id": section_id,
                "title": safe_text(section.get("title"), limit=240),
                "description": safe_text(section.get("description"), limit=800),
                "section_type": safe_text(section.get("section_type"), limit=32)
                or "mixed",
                "requires_data": bool(section.get("requires_data", False)),
                "requires_chart": bool(section.get("requires_chart", False)),
            }
        )
    return result


def _hypotheses(
    state: Mapping[str, Any], authorized_ids: set[str]
) -> List[Dict[str, Any]]:
    fact_ids = {
        evidence_id(item)
        for item in mapping_list(state.get("facts", []))
        if evidence_id(item) in authorized_ids
    }
    result = []
    for item in mapping_list(state.get("hypotheses", [])):
        hypothesis_id = str(item.get("id", "")).strip()
        if not hypothesis_id:
            continue
        raw_status = str(item.get("status", "unverified")).lower()
        result.append(
            {
                "hypothesis_id": hypothesis_id,
                "content": safe_text(item.get("content"), limit=1000),
                "status": _STATUS.get(raw_status, "UNVERIFIED"),
                "support_score": round(_float(item.get("support_score")), 6),
                "refute_score": round(_float(item.get("refute_score")), 6),
                "supporting_fact_ids": [
                    item_id
                    for item_id in unique_strings(item.get("supporting_fact_ids", []))
                    if item_id in fact_ids
                ],
                "refuting_fact_ids": [
                    item_id
                    for item_id in unique_strings(item.get("refuting_fact_ids", []))
                    if item_id in fact_ids
                ],
                "independent_support_sources": _int(
                    item.get("independent_support_sources")
                ),
                "independent_refute_sources": _int(
                    item.get("independent_refute_sources")
                ),
            }
        )
    return result


def _major_facts(
    state: Mapping[str, Any], authorized_ids: set[str], limit: int
) -> List[Dict[str, Any]]:
    candidates = []
    for order, item in enumerate(mapping_list(state.get("facts", []))):
        item_id = evidence_id(item)
        if item_id not in authorized_ids:
            continue
        priority = (
            0 if item.get("related_hypothesis") else 1,
            -_float(item.get("credibility_score")),
            order,
        )
        candidates.append((priority, item_id, item))
    candidates.sort(key=lambda value: value[0])
    return [
        {
            "id": item_id,
            "content": safe_text(item.get("content"), limit=1200),
            "related_sections": unique_strings(item.get("related_sections", [])),
            "credibility_score": round(_float(item.get("credibility_score")), 4),
            "related_hypothesis": str(item.get("related_hypothesis") or ""),
            "hypothesis_stance": safe_text(item.get("hypothesis_stance"), limit=16),
            "evidence_strength": safe_text(item.get("evidence_strength"), limit=16),
        }
        for _, item_id, item in candidates[:limit]
    ]


def _major_data(
    state: Mapping[str, Any], authorized_ids: set[str], limit: int
) -> List[Dict[str, Any]]:
    result: List[Dict[str, Any]] = []
    for field in ("data_points", "time_series", "distributions"):
        for item in mapping_list(state.get(field, [])):
            item_id = evidence_id(item)
            parent_ids = [
                parent_id
                for parent_id in flatten_citation_evidence_ids(
                    state, unique_strings(item.get("input_evidence_ids", []))
                )
                if parent_id in authorized_ids
            ]
            if field == "data_points" and item_id in authorized_ids:
                citation_ids = [item_id]
            else:
                citation_ids = parent_ids
            if not citation_ids:
                continue
            compact: Dict[str, Any] = {
                "id": item_id,
                "kind": field[:-1] if field.endswith("s") else field,
                "name": safe_text(
                    item.get("name") or item.get("metric"), limit=300
                ),
                "unit": safe_text(item.get("unit"), limit=80),
                "related_sections": unique_strings(item.get("related_sections", [])),
                "input_evidence_ids": citation_ids,
            }
            if "value" in item:
                compact["value"] = item.get("value")
            if "year" in item:
                compact["year"] = item.get("year")
            if isinstance(item.get("data"), list):
                compact["data"] = item["data"][:20]
            result.append(compact)
            if len(result) >= limit:
                return result
    return result


def _insights(
    state: Mapping[str, Any], authorized_ids: set[str], limit: int
) -> List[Dict[str, Any]]:
    result = []
    for item in mapping_list(state.get("insight_records", [])):
        item_id = evidence_id(item)
        if item_id not in authorized_ids:
            continue
        result.append(
            {
                "id": item_id,
                "content": safe_text(item.get("content"), limit=1000),
                "related_sections": unique_strings(item.get("related_sections", [])),
                "input_evidence_ids": flatten_citation_evidence_ids(
                    state, unique_strings(item.get("input_evidence_ids", []))
                ),
            }
        )
        if len(result) >= limit:
            break
    return result


def _derived(
    state: Mapping[str, Any], authorized_ids: set[str], limit: int
) -> List[Dict[str, Any]]:
    result = []
    for item in mapping_list(state.get("derived_artifacts", [])):
        item_id = evidence_id(item)
        if item_id not in authorized_ids or item.get("eligible_for_report") is not True:
            continue
        result.append(
            {
                "id": item_id,
                "artifact_type": safe_text(item.get("artifact_type"), limit=120),
                "output": safe_text(item.get("output"), limit=1200),
                "related_sections": unique_strings(item.get("related_sections", [])),
                "input_evidence_ids": flatten_citation_evidence_ids(
                    state, unique_strings(item.get("input_evidence_ids", []))
                ),
                "semantic_validation": safe_text(
                    item.get("semantic_validation"), limit=80
                ),
            }
        )
        if len(result) >= limit:
            break
    return result


def _chart_input_ids(chart: Mapping[str, Any]) -> List[str]:
    result = unique_strings(chart.get("input_evidence_ids", []))
    provenance = chart.get("provenance")
    if isinstance(provenance, Mapping):
        result.extend(unique_strings(provenance.get("input_evidence_ids", [])))
    return list(dict.fromkeys(result))


def _charts(state: Mapping[str, Any], limit: int) -> List[Dict[str, Any]]:
    result = []
    seen = set()
    for chart in mapping_list(state.get("charts", [])):
        chart_id = str(chart.get("id", "")).strip()
        if not chart_id or chart_id in seen:
            continue
        seen.add(chart_id)
        direct_ids = _chart_input_ids(chart)
        lineage = flatten_citation_evidence_ids(state, direct_ids)
        related_sections = unique_strings(chart.get("related_sections", []))
        related_sections.extend(related_sections_for_lineage(state, direct_ids))
        related_sections = list(dict.fromkeys(related_sections))
        explicit_section = str(chart.get("section_id") or "")
        if explicit_section not in related_sections:
            explicit_section = related_sections[0] if related_sections else ""
        result.append(
            {
                "id": chart_id,
                "title": safe_text(chart.get("title"), limit=240),
                "type": safe_text(
                    chart.get("type") or chart.get("chart_type"), limit=64
                ),
                "section_id": explicit_section,
                "related_sections": related_sections,
                "input_evidence_ids": lineage,
                "has_render_config": has_valid_chart_render_config(chart),
                "eligible_for_report": bool(
                    chart.get("eligible_for_report") is True
                    and has_valid_chart_render_config(chart)
                    and has_authorized_chart_data(state, chart)
                    and lineage
                    and related_sections
                ),
            }
        )
        if len(result) >= limit:
            break
    return result


def _knowledge_graph(state: Mapping[str, Any]) -> Dict[str, Any]:
    graph = state.get("knowledge_graph", {})
    if not isinstance(graph, Mapping):
        return {"nodes": [], "edges": []}
    nodes = [
        {
            "id": str(node.get("id", "")),
            "name": safe_text(node.get("name"), limit=120),
            "type": safe_text(node.get("type"), limit=48),
        }
        for node in mapping_list(graph.get("nodes", []))[:20]
        if node.get("id")
    ]
    node_ids = {node["id"] for node in nodes}
    edges = [
        {
            "source": str(edge.get("source", "")),
            "target": str(edge.get("target", "")),
            "relation": safe_text(edge.get("relation"), limit=120),
        }
        for edge in mapping_list(graph.get("edges", []))[:30]
        if str(edge.get("source", "")) in node_ids
        and str(edge.get("target", "")) in node_ids
    ]
    return {"nodes": nodes, "edges": edges}


def _coverage(
    state: MutableMapping[str, Any],
    authorized_ids: set[str],
) -> Dict[str, Dict[str, Any]]:
    builder = SectionContextBuilder()
    result: Dict[str, Dict[str, Any]] = {}
    for section in mapping_list(state.get("outline", [])):
        section_id = str(section.get("id", "")).strip()
        if not section_id:
            continue
        context = builder.build(state, section, record_gap=False)
        ids = [item_id for item_id in context.evidence_ids if item_id in authorized_ids]
        result[section_id] = {
            "evidence_ids": ids,
            "facts": sum(evidence_id(item) in ids for item in context.facts),
            "data_points": sum(
                evidence_id(item) in ids for item in context.data_points
            ),
            "insights": sum(evidence_id(item) in ids for item in context.insights),
            "derived_artifacts": sum(
                evidence_id(item) in ids for item in context.derived_artifacts
            ),
            "has_gap": not bool(ids),
        }
    return result


def build_research_synthesis(
    state: MutableMapping[str, Any],
    *,
    max_facts: int = 40,
    max_data: int = 30,
    max_insights: int = 20,
    max_derived: int = 12,
    max_charts: int = 20,
) -> ResearchSynthesis:
    """Build the compact global-understanding artifact for Narrative Planner."""

    authorized = _citation_authorized_ids(state)
    authorized_set = set(authorized)
    hypotheses = _hypotheses(state, authorized_set)
    charts = _charts(state, max_charts)
    synthesis: Dict[str, Any] = {
        "version": "research_synthesis_v2",
        "query": safe_text(state.get("query"), limit=2000),
        "outline": _compact_outline(state),
        "research_questions": [
            safe_text(item, limit=600)
            for item in state.get("research_questions", []) or []
            if safe_text(item, limit=600)
        ][:20],
        "key_entities": [
            safe_text(item, limit=160)
            for item in state.get("key_entities", []) or []
            if safe_text(item, limit=160)
        ][:30],
        "hypothesis_results": hypotheses,
        "major_facts": _major_facts(state, authorized_set, max_facts),
        "major_data": _major_data(state, authorized_set, max_data),
        "major_insights": _insights(state, authorized_set, max_insights),
        "major_derived_artifacts": _derived(
            state, authorized_set, max_derived
        ),
        "chart_catalog": charts,
        "knowledge_graph_digest": _knowledge_graph(state),
        "evidence_gaps": [
            {
                "id": str(gap.get("id", "")),
                "section_id": str(gap.get("section_id", "")),
                "missing": safe_text(gap.get("missing"), limit=600),
                "status": safe_text(gap.get("status"), limit=24) or "OPEN",
            }
            for gap in mapping_list(state.get("evidence_gaps", []))
            if gap.get("status", "OPEN") != "RESOLVED"
        ][:30],
        "section_evidence_coverage": _coverage(state, authorized_set),
        "available_evidence_ids": authorized,
        "available_hypothesis_ids": [
            item["hypothesis_id"] for item in hypotheses
        ],
        "available_chart_ids": [
            item["id"]
            for item in charts
            if item.get("eligible_for_report") is True
        ],
    }
    synthesis["digest"] = canonical_digest(synthesis)
    return synthesis  # type: ignore[return-value]
