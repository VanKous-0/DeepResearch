"""Validated global narrative planning with a deterministic fallback."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Mapping

from .models import (
    REPORT_PLAN_VERSION,
    ReportPlan,
    canonical_digest,
    mapping_list,
    safe_text,
    stable_id,
    unique_strings,
)
from .validators import factual_numeric_tokens, reportable_numeric_tokens


_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_ANSWER_STATUS = {"answered", "partial", "unresolved"}


def _json_object(value: Any) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping):
        nested = value.get("report_plan")
        return nested if isinstance(nested, Mapping) else value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(parsed, Mapping):
        return None
    nested = parsed.get("report_plan")
    return nested if isinstance(nested, Mapping) else parsed


def _evidence_numeric_authority(
    synthesis: Mapping[str, Any],
) -> Dict[str, set[str]]:
    result: Dict[str, set[str]] = {}
    for field in (
        "major_facts",
        "major_data",
        "major_insights",
        "major_derived_artifacts",
    ):
        for item in mapping_list(synthesis.get(field, [])):
            item_id = str(item.get("id", "")).strip()
            if not item_id:
                continue
            result[item_id] = reportable_numeric_tokens(item)
    return result


def _safe_planned_claim(
    value: Any,
    evidence_ids: List[str],
    evidence_numbers: Mapping[str, set[str]],
) -> str:
    text = safe_text(value, limit=1200)
    if not text or _URL.search(text):
        return ""
    supported_numbers = set()
    for item_id in evidence_ids:
        supported_numbers.update(evidence_numbers.get(item_id, set()))
    if not factual_numeric_tokens(text).issubset(supported_numbers):
        return ""
    return text


def _safe_editorial_text(value: Any, *, limit: int = 1000) -> str:
    text = safe_text(value, limit=limit)
    return "" if _URL.search(text) else text


def _hypothesis_role(status: str) -> str:
    return {
        "SUPPORTED": "Use the underlying supporting facts for a qualified supported finding.",
        "REFUTED": "Explain that the underlying facts do not support the original hypothesis.",
        "CONTESTED": "Present supporting and refuting facts as conflicting signals.",
        "UNVERIFIED": "State that the available evidence is insufficient for a reliable finding.",
    }.get(status, "State the evidence limitation explicitly.")


def _claim_catalog(synthesis: Mapping[str, Any]) -> Dict[str, str]:
    result: Dict[str, str] = {}
    evidence_numbers = _evidence_numeric_authority(synthesis)
    for field, content_fields in (
        ("major_facts", ("content",)),
        ("major_data", ("name",)),
        ("major_insights", ("content",)),
        ("major_derived_artifacts", ("output",)),
    ):
        for item in mapping_list(synthesis.get(field, [])):
            item_id = str(item.get("id", "")).strip()
            if not item_id:
                continue
            text = next(
                (
                    safe_text(item.get(key), limit=1200)
                    for key in content_fields
                    if safe_text(item.get(key), limit=1200)
                ),
                "",
            )
            if text and factual_numeric_tokens(text).issubset(
                evidence_numbers.get(item_id, set())
            ):
                result[item_id] = text
    return result


def fallback_report_plan(synthesis: Mapping[str, Any]) -> ReportPlan:
    """Construct a minimal, non-inventive plan in original outline order."""

    coverage = synthesis.get("section_evidence_coverage", {})
    coverage = coverage if isinstance(coverage, Mapping) else {}
    claim_text = _claim_catalog(synthesis)
    hypothesis_ids_by_fact: Dict[str, List[str]] = {}
    for hypothesis in mapping_list(synthesis.get("hypothesis_results", [])):
        hypothesis_id = str(hypothesis.get("hypothesis_id", "")).strip()
        if not hypothesis_id:
            continue
        for fact_id in unique_strings(hypothesis.get("supporting_fact_ids", [])):
            hypothesis_ids_by_fact.setdefault(fact_id, []).append(hypothesis_id)
        for fact_id in unique_strings(hypothesis.get("refuting_fact_ids", [])):
            hypothesis_ids_by_fact.setdefault(fact_id, []).append(hypothesis_id)
    eligible_charts = [
        item
        for item in mapping_list(synthesis.get("chart_catalog", []))
        if item.get("eligible_for_report") is True and item.get("id")
    ]
    assigned_charts: set[str] = set()
    sections: List[Dict[str, Any]] = []
    for section in mapping_list(synthesis.get("outline", [])):
        section_id = str(section.get("id", "")).strip()
        if not section_id:
            continue
        section_coverage = coverage.get(section_id, {})
        section_coverage = (
            section_coverage if isinstance(section_coverage, Mapping) else {}
        )
        claims = []
        for item_id in unique_strings(section_coverage.get("evidence_ids", [])):
            text = claim_text.get(item_id, "")
            if not text:
                continue
            claims.append(
                {
                    "claim_id": stable_id(
                        "claim", {"section_id": section_id, "evidence_id": item_id}
                    ),
                    "claim": text,
                    "evidence_ids": [item_id],
                    "hypothesis_ids": list(
                        dict.fromkeys(hypothesis_ids_by_fact.get(item_id, []))
                    ),
                }
            )
            if len(claims) == 3:
                break
        figure_ids = []
        for chart in eligible_charts:
            chart_id = str(chart.get("id", ""))
            if chart_id in assigned_charts:
                continue
            related = unique_strings(chart.get("related_sections", []))
            if section_id not in related:
                continue
            figure_ids.append(chart_id)
            assigned_charts.add(chart_id)
        sections.append(
            {
                "section_id": section_id,
                "purpose": safe_text(
                    section.get("description") or section.get("title"), limit=800
                ),
                "key_questions": [],
                "planned_claims": claims,
                "figure_ids": figure_ids,
                "must_cover": [claim["claim"] for claim in claims],
                "avoid_repeating": [],
                "bridge_from_previous": "",
                "setup_for_next": "",
            }
        )

    hypothesis_synthesis = []
    uncertainties = []
    for hypothesis in mapping_list(synthesis.get("hypothesis_results", [])):
        hypothesis_id = str(hypothesis.get("hypothesis_id", "")).strip()
        if not hypothesis_id:
            continue
        status = str(hypothesis.get("status", "UNVERIFIED")).upper()
        evidence_ids = list(
            dict.fromkeys(
                unique_strings(hypothesis.get("supporting_fact_ids", []))
                + unique_strings(hypothesis.get("refuting_fact_ids", []))
            )
        )
        hypothesis_synthesis.append(
            {
                "hypothesis_id": hypothesis_id,
                "status": status,
                "role_in_report": _hypothesis_role(status),
                "evidence_ids": evidence_ids,
            }
        )
        if status in {"CONTESTED", "UNVERIFIED"}:
            uncertainties.append(safe_text(hypothesis.get("content"), limit=800))

    query = safe_text(synthesis.get("query"), limit=1200)
    plan: Dict[str, Any] = {
        "version": REPORT_PLAN_VERSION,
        "thesis": f"围绕“{query}”组织证据支持的研究判断。" if query else "组织证据支持的研究判断。",
        "narrative_arc": [section["purpose"] for section in sections if section["purpose"]],
        "research_question_synthesis": [
            {
                "question": question,
                "answer_status": "unresolved",
                "evidence_ids": [],
            }
            for question in unique_strings(synthesis.get("research_questions", []))
        ],
        "hypothesis_synthesis": hypothesis_synthesis,
        "sections": sections,
        "executive_summary_focus": [query] if query else [],
        "conclusion_focus": [
            item["hypothesis_id"] for item in hypothesis_synthesis
        ],
        "uncertainties": [item for item in uncertainties if item],
        "planning_mode": "fallback",
        "validation_warnings": [],
    }
    plan["digest"] = canonical_digest(plan)
    return plan  # type: ignore[return-value]


def validate_report_plan(
    raw_plan: Mapping[str, Any], synthesis: Mapping[str, Any]
) -> ReportPlan:
    """Remove every out-of-authority ID and preserve original outline order."""

    fallback = fallback_report_plan(synthesis)
    warnings: List[str] = []
    evidence_ids = set(unique_strings(synthesis.get("available_evidence_ids", [])))
    hypothesis_ids = set(unique_strings(synthesis.get("available_hypothesis_ids", [])))
    chart_ids = set(unique_strings(synthesis.get("available_chart_ids", [])))
    chart_sections = {
        str(item.get("id")): set(
            unique_strings(item.get("related_sections", []))
        )
        for item in mapping_list(synthesis.get("chart_catalog", []))
        if item.get("eligible_for_report") is True
        and str(item.get("id", "")) in chart_ids
    }
    evidence_numbers = _evidence_numeric_authority(synthesis)
    coverage = synthesis.get("section_evidence_coverage", {})
    coverage = coverage if isinstance(coverage, Mapping) else {}
    outline = mapping_list(synthesis.get("outline", []))
    outline_ids = [str(item.get("id", "")).strip() for item in outline]
    outline_ids = [item for item in outline_ids if item]
    hypothesis_evidence_by_id = {
        str(item.get("hypothesis_id")): set(
            unique_strings(item.get("supporting_fact_ids", []))
            + unique_strings(item.get("refuting_fact_ids", []))
        )
        for item in mapping_list(synthesis.get("hypothesis_results", []))
        if item.get("hypothesis_id")
    }

    supplied_sections: Dict[str, Mapping[str, Any]] = {}
    for item in mapping_list(raw_plan.get("sections", [])):
        section_id = str(item.get("section_id", "")).strip()
        if section_id not in outline_ids:
            if section_id:
                warnings.append(f"removed unknown section_id:{section_id}")
            continue
        supplied_sections.setdefault(section_id, item)

    fallback_by_id = {
        item["section_id"]: item for item in fallback["sections"]
    }
    sections = []
    valid_claim_ids: set[str] = set()
    assigned_chart_ids: set[str] = set()
    for outline_item in outline:
        section_id = str(outline_item.get("id", "")).strip()
        supplied = supplied_sections.get(section_id, {})
        default = fallback_by_id[section_id]
        section_scope = coverage.get(section_id, {})
        section_scope = section_scope if isinstance(section_scope, Mapping) else {}
        allowed = set(unique_strings(section_scope.get("evidence_ids", []))) & evidence_ids
        claims = []
        for raw_claim in mapping_list(supplied.get("planned_claims", [])):
            raw_evidence = unique_strings(raw_claim.get("evidence_ids", []))
            valid_evidence = [item for item in raw_evidence if item in allowed]
            if raw_evidence != valid_evidence:
                warnings.append(f"removed out-of-scope evidence from {section_id}")
            if not valid_evidence:
                continue
            claim = _safe_planned_claim(
                raw_claim.get("claim"), valid_evidence, evidence_numbers
            )
            if not claim:
                warnings.append(f"removed unsafe or unsupported claim from {section_id}")
                continue
            requested_hypotheses = unique_strings(
                raw_claim.get("hypothesis_ids", [])
            )
            valid_hypotheses = [
                item
                for item in requested_hypotheses
                if item in hypothesis_ids
                and hypothesis_evidence_by_id.get(item, set()).intersection(
                    valid_evidence
                )
            ]
            if requested_hypotheses != valid_hypotheses:
                warnings.append(
                    f"removed ungrounded hypothesis link from {section_id}"
                )
            claim_id = str(raw_claim.get("claim_id", "")).strip()
            if not claim_id or claim_id in valid_claim_ids:
                claim_id = stable_id(
                    "claim",
                    {
                        "section_id": section_id,
                        "claim": claim,
                        "evidence_ids": valid_evidence,
                    },
                )
            valid_claim_ids.add(claim_id)
            claims.append(
                {
                    "claim_id": claim_id,
                    "claim": claim,
                    "evidence_ids": valid_evidence,
                    "hypothesis_ids": valid_hypotheses,
                }
            )
        if not claims and not supplied:
            claims = default["planned_claims"]

        figures = []
        for item in unique_strings(supplied.get("figure_ids", [])):
            if (
                item not in chart_ids
                or item in assigned_chart_ids
                or section_id not in chart_sections.get(item, set())
            ):
                warnings.append(
                    f"removed invalid chart assignment from {section_id}:{item}"
                )
                continue
            figures.append(item)
            assigned_chart_ids.add(item)
        sections.append(
            {
                "section_id": section_id,
                "purpose": _safe_editorial_text(supplied.get("purpose"), limit=800)
                or default["purpose"],
                "key_questions": [
                    text
                    for value in supplied.get("key_questions", []) or []
                    if (text := _safe_editorial_text(value, limit=600))
                ][:12],
                "planned_claims": claims,
                "figure_ids": figures,
                "must_cover": [
                    text
                    for value in supplied.get("must_cover", []) or []
                    if (text := _safe_editorial_text(value, limit=800))
                ][:20],
                "avoid_repeating": [
                    text
                    for value in supplied.get("avoid_repeating", []) or []
                    if (text := _safe_editorial_text(value, limit=800))
                ][:20],
                "bridge_from_previous": _safe_editorial_text(
                    supplied.get("bridge_from_previous"), limit=600
                ),
                "setup_for_next": _safe_editorial_text(
                    supplied.get("setup_for_next"), limit=600
                ),
            }
        )

    canonical_hypotheses = {
        str(item.get("hypothesis_id")): item
        for item in mapping_list(synthesis.get("hypothesis_results", []))
        if item.get("hypothesis_id")
    }
    supplied_hypotheses = {
        str(item.get("hypothesis_id")): item
        for item in mapping_list(raw_plan.get("hypothesis_synthesis", []))
        if str(item.get("hypothesis_id", "")) in hypothesis_ids
    }
    hypothesis_synthesis = []
    for hypothesis_id in unique_strings(synthesis.get("available_hypothesis_ids", [])):
        canonical = canonical_hypotheses[hypothesis_id]
        supplied = supplied_hypotheses.get(hypothesis_id, {})
        status = str(canonical.get("status", "UNVERIFIED")).upper()
        canonical_evidence = list(
            dict.fromkeys(
                unique_strings(canonical.get("supporting_fact_ids", []))
                + unique_strings(canonical.get("refuting_fact_ids", []))
            )
        )
        requested = unique_strings(supplied.get("evidence_ids", []))
        allowed_hypothesis_evidence = [
            item for item in requested if item in canonical_evidence and item in evidence_ids
        ]
        hypothesis_synthesis.append(
            {
                "hypothesis_id": hypothesis_id,
                "status": status,
                "role_in_report": _safe_editorial_text(
                    supplied.get("role_in_report"), limit=800
                )
                or _hypothesis_role(status),
                "evidence_ids": allowed_hypothesis_evidence or [
                    item for item in canonical_evidence if item in evidence_ids
                ],
            }
        )

    known_questions = set(unique_strings(synthesis.get("research_questions", [])))
    question_synthesis = []
    for item in mapping_list(raw_plan.get("research_question_synthesis", [])):
        question = safe_text(item.get("question"), limit=600)
        if question not in known_questions:
            continue
        status = str(item.get("answer_status", "unresolved")).lower()
        question_synthesis.append(
            {
                "question": question,
                "answer_status": status if status in _ANSWER_STATUS else "unresolved",
                "evidence_ids": [
                    evidence_id
                    for evidence_id in unique_strings(item.get("evidence_ids", []))
                    if evidence_id in evidence_ids
                ],
            }
        )
    if not question_synthesis:
        question_synthesis = fallback["research_question_synthesis"]

    all_evidence_numbers = set()
    for numbers in evidence_numbers.values():
        all_evidence_numbers.update(numbers)

    def global_text(value: Any, limit: int) -> str:
        text = _safe_editorial_text(value, limit=limit)
        if text and factual_numeric_tokens(text).issubset(all_evidence_numbers):
            return text
        return ""

    plan: Dict[str, Any] = {
        "version": REPORT_PLAN_VERSION,
        "thesis": global_text(raw_plan.get("thesis"), 1200) or fallback["thesis"],
        "narrative_arc": [
            text
            for value in raw_plan.get("narrative_arc", []) or []
            if (text := global_text(value, 800))
        ]
        or [section["purpose"] for section in sections if section["purpose"]],
        "research_question_synthesis": question_synthesis,
        "hypothesis_synthesis": hypothesis_synthesis,
        "sections": sections,
        "executive_summary_focus": [
            text
            for value in raw_plan.get("executive_summary_focus", []) or []
            if (text := global_text(value, 800))
        ][:20],
        "conclusion_focus": [
            text
            for value in raw_plan.get("conclusion_focus", []) or []
            if (text := global_text(value, 800))
        ][:20],
        "uncertainties": [
            text
            for value in raw_plan.get("uncertainties", []) or []
            if (text := global_text(value, 800))
        ][:20]
        or fallback["uncertainties"],
        "planning_mode": "llm_validated",
        "validation_warnings": list(dict.fromkeys(warnings)),
    }
    plan["digest"] = canonical_digest(plan)
    return plan  # type: ignore[return-value]


class NarrativePlanner:
    """Prompt/validation boundary; the caller remains the LLM owner."""

    SYSTEM_PROMPT = (
        "You plan the argument structure of a completed research report. You may "
        "organize only the supplied section, evidence, hypothesis, and chart IDs. "
        "You may not create facts, numbers, sources, URLs, or IDs."
    )

    @staticmethod
    def build_prompt(synthesis: Mapping[str, Any]) -> str:
        return (
            "Build one JSON report_plan with version writer_v2, thesis, narrative_arc, "
            "research_question_synthesis, hypothesis_synthesis, sections, "
            "executive_summary_focus, conclusion_focus, and uncertainties. Preserve "
            "the supplied outline order. Every planned claim must contain at least "
            "one supplied evidence ID; a hypothesis ID is never evidence. Do not "
            "output URLs or new numeric facts.\n\nResearch synthesis:\n"
            + json.dumps(synthesis, ensure_ascii=False, separators=(",", ":"))
        )

    @staticmethod
    def fallback(synthesis: Mapping[str, Any]) -> ReportPlan:
        return fallback_report_plan(synthesis)

    @staticmethod
    def resolve(response: Any, synthesis: Mapping[str, Any]) -> ReportPlan:
        raw = _json_object(response)
        if raw is None or not mapping_list(raw.get("sections", [])):
            plan = fallback_report_plan(synthesis)
            plan["validation_warnings"] = [
                "planner response was invalid or missing sections"
            ]
            plan["digest"] = canonical_digest(
                {key: value for key, value in plan.items() if key != "digest"}
            )
            return plan
        try:
            return validate_report_plan(raw, synthesis)
        except (KeyError, TypeError, ValueError):
            plan = fallback_report_plan(synthesis)
            plan["validation_warnings"] = ["planner validation failed; fallback used"]
            plan["digest"] = canonical_digest(
                {key: value for key, value in plan.items() if key != "digest"}
            )
            return plan
