"""JSON-safe contracts shared by the Writer V2 reporting stages.

The reporting package deliberately returns plain dictionaries and lists.  These
objects may be copied into ``ResearchState`` and therefore must remain compatible
with LangGraph's durable checkpointers.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Mapping, MutableMapping, TypedDict

try:  # Python 3.10 compatibility.
    from typing import NotRequired
except ImportError:  # pragma: no cover
    from typing_extensions import NotRequired


REPORT_PLAN_VERSION = "writer_v2"


class HypothesisSynthesis(TypedDict):
    hypothesis_id: str
    content: str
    status: str
    support_score: float
    refute_score: float
    supporting_fact_ids: List[str]
    refuting_fact_ids: List[str]
    independent_support_sources: int
    independent_refute_sources: int


class ResearchSynthesis(TypedDict):
    version: str
    query: str
    outline: List[Dict[str, Any]]
    research_questions: List[str]
    key_entities: List[str]
    hypothesis_results: List[HypothesisSynthesis]
    major_facts: List[Dict[str, Any]]
    major_data: List[Dict[str, Any]]
    major_insights: List[Dict[str, Any]]
    major_derived_artifacts: List[Dict[str, Any]]
    chart_catalog: List[Dict[str, Any]]
    knowledge_graph_digest: Dict[str, Any]
    evidence_gaps: List[Dict[str, Any]]
    section_evidence_coverage: Dict[str, Dict[str, Any]]
    available_evidence_ids: List[str]
    available_hypothesis_ids: List[str]
    available_chart_ids: List[str]
    digest: str


class PlannedClaim(TypedDict):
    claim_id: str
    claim: str
    evidence_ids: List[str]
    hypothesis_ids: List[str]


class ReportSectionPlan(TypedDict):
    section_id: str
    purpose: str
    key_questions: List[str]
    planned_claims: List[PlannedClaim]
    figure_ids: List[str]
    must_cover: List[str]
    avoid_repeating: List[str]
    bridge_from_previous: str
    setup_for_next: str


class ReportPlan(TypedDict):
    version: str
    thesis: str
    narrative_arc: List[str]
    research_question_synthesis: List[Dict[str, Any]]
    hypothesis_synthesis: List[Dict[str, Any]]
    sections: List[ReportSectionPlan]
    executive_summary_focus: List[str]
    conclusion_focus: List[str]
    uncertainties: List[str]
    planning_mode: str
    validation_warnings: List[str]
    digest: str


class FigureManifestEntry(TypedDict):
    figure_id: str
    chart_id: str
    section_id: str
    order: int
    title: str
    caption: str
    purpose: str
    input_evidence_ids: List[str]
    chart_type: str
    eligible_for_report: bool


class EditorialAction(TypedDict):
    action_id: str
    target_section: str
    type: str
    priority: str
    instruction: str
    related_claim_ids: List[str]
    allowed_evidence_ids: List[str]
    chart_id: NotRequired[str]
    source: str


class SectionPacket(TypedDict):
    section: Dict[str, Any]
    narrative: Dict[str, Any]
    hypotheses: List[Dict[str, Any]]
    evidence: Dict[str, List[Dict[str, Any]]]
    figures: List[Dict[str, Any]]
    adjacent_context: Dict[str, Any]
    evidence_gaps: List[Dict[str, Any]]
    allowed_evidence_ids: List[str]
    allowed_chart_ids: List[str]
    original_content: NotRequired[str]
    editorial_actions: NotRequired[List[EditorialAction]]


def safe_text(value: Any, *, limit: int | None = None) -> str:
    """Return compact text without silently stringifying structured objects."""

    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if limit is not None and len(text) > limit:
        return text[: max(0, limit - 1)].rstrip() + "…"
    return text


def unique_strings(values: Any) -> List[str]:
    """Normalize an iterable of IDs while preserving deterministic first order."""

    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)):
        return []
    result: List[str] = []
    seen = set()
    for value in values:
        item = str(value).strip() if value is not None else ""
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def mapping_list(value: Any) -> List[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def json_safe_copy(value: Any) -> Any:
    """Copy a value into the strict JSON subset used by durable state.

    Unsupported runtime objects fail loudly instead of being hidden behind
    ``default=str``. Tuples are converted to lists; sets and class instances are
    rejected because they must never enter a checkpoint.
    """

    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError("non-finite floats are not JSON-safe")
        return value
    if isinstance(value, Mapping):
        copied: MutableMapping[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("checkpoint mapping keys must be strings")
            copied[key] = json_safe_copy(item)
        return dict(copied)
    if isinstance(value, (list, tuple)):
        return [json_safe_copy(item) for item in value]
    raise TypeError(f"{type(value).__name__} is not JSON-safe")


def canonical_digest(value: Any) -> str:
    """Hash a JSON-safe value using stable key ordering and separators."""

    payload = json.dumps(
        json_safe_copy(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def stable_id(prefix: str, value: Any, *, length: int = 16) -> str:
    return f"{prefix}_{canonical_digest(value)[:length]}"
