"""Programmatic figure binding and provenance flattening.

Charts are presentation artifacts, never citation authorities.  A report figure
is eligible only when it points at a real renderable chart and its lineage can be
flattened to IDs accepted by the existing ``CitationResolver``.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping

from ..chart_safety import (
    chart_data_matches_records,
    has_structural_chart_data,
    sanitize_echarts_option,
    valid_base64_image,
)
from ..quality_pipeline import CHART_MARKER_ID, CitationResolver, evidence_id
from .models import FigureManifestEntry, mapping_list, safe_text, stable_id, unique_strings
from .validators import factual_numeric_tokens, reportable_numeric_tokens


# Chart IDs must satisfy the shared chart marker contract so an approved
# figure can always be recognized as a standalone marker line.
_SAFE_ID = re.compile(rf"^{CHART_MARKER_ID}$")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)


def has_valid_chart_render_config(chart: Mapping[str, Any]) -> bool:
    """Return whether the approved chart object has a usable render payload."""

    option = sanitize_echarts_option(chart.get("echarts_option"))
    if option and has_structural_chart_data(
        option, chart.get("type") or chart.get("chart_type")
    ):
        return True
    return valid_base64_image(chart.get("image_base64"))


def _artifact_index(state: Mapping[str, Any]) -> Dict[str, Mapping[str, Any]]:
    """Index evidence and intermediate lineage nodes without changing authority."""

    result: Dict[str, Mapping[str, Any]] = {}
    # First occurrence wins. Canonical evidence collections deliberately precede
    # analysis intermediates and chart objects.
    for field in (
        "facts",
        "data_points",
        "derived_artifacts",
        "insight_records",
        "insights",
        "time_series",
        "distributions",
        "charts",
    ):
        for item in state.get(field, []) or []:
            if not isinstance(item, Mapping):
                continue
            item_id = evidence_id(item)
            if item_id:
                result.setdefault(item_id, item)
    return result


def has_authorized_chart_data(
    state: Mapping[str, Any], chart: Mapping[str, Any]
) -> bool:
    """Revalidate chart semantics from durable state, not a model flag.

    This catches restored/legacy chart objects that claim report eligibility
    while plotting values absent from their declared structured inputs.
    """

    option = sanitize_echarts_option(chart.get("echarts_option"))
    if option:
        index = _artifact_index(state)
        candidate_ids = unique_strings(chart.get("input_data_ids", []))
        candidate_ids.extend(unique_strings(chart.get("input_evidence_ids", [])))
        records = [index[item_id] for item_id in candidate_ids if item_id in index]
        return bool(records) and chart_data_matches_records(option, records)
    if valid_base64_image(chart.get("image_base64")):
        return chart.get("semantic_validation") == "passed"
    return False


def figure_metadata_numbers_authorized(
    state: Mapping[str, Any], chart: Mapping[str, Any]
) -> bool:
    """Require title/caption/purpose numbers to come from the figure lineage.

    Model-authored figure metadata must not introduce factual numbers
    (values, years, percentages, amounts) that the figure's declared input
    lineage cannot authorize. Fails closed: any numeric token in title,
    subtitle, caption, or purpose outside the lineage's reportable numbers
    disqualifies the figure.
    """

    index = _artifact_index(state)
    authority: set[str] = set()
    visiting: set[str] = set()

    def walk(item_id: str) -> None:
        if not item_id or item_id in visiting:
            return
        visiting.add(item_id)
        item = index.get(item_id)
        if item is None:
            return
        authority.update(reportable_numeric_tokens(item))
        for parent_id in _parent_ids(item):
            walk(parent_id)

    for item_id in _parent_ids(chart):
        walk(item_id)

    for field in ("title", "caption", "subtitle", "purpose"):
        text = chart.get(field)
        if isinstance(text, str) and text:
            if not factual_numeric_tokens(text).issubset(authority):
                return False
    return True


def _parent_ids(item: Mapping[str, Any]) -> List[str]:
    candidates: List[str] = []
    for key in ("input_evidence_ids", "input_data_ids", "data_ids"):
        candidates.extend(unique_strings(item.get(key, [])))
    for container_key in ("provenance", "metadata"):
        container = item.get(container_key)
        if not isinstance(container, Mapping):
            continue
        for key in ("input_evidence_ids", "input_data_ids", "data_ids"):
            candidates.extend(unique_strings(container.get(key, [])))
    return list(dict.fromkeys(candidates))


def flatten_citation_evidence_ids(
    state: Mapping[str, Any], candidate_ids: Iterable[Any]
) -> List[str]:
    """Resolve lineage nodes to citation-authorized evidence IDs.

    Opaque chart/time-series/distribution IDs are never returned.  Insight nodes
    prefer their canonical parents.  A derived artifact may be returned only
    when it is explicitly report-eligible and the current ``CitationResolver``
    can bind it to a canonical source.
    """

    index = _artifact_index(state)
    resolver = CitationResolver(state)
    canonical_ids = {
        evidence_id(item)
        for field in ("facts", "data_points", "derived_artifacts")
        for item in state.get(field, []) or []
        if isinstance(item, Mapping) and evidence_id(item)
    }
    derived_ids = {
        evidence_id(item)
        for item in state.get("derived_artifacts", []) or []
        if isinstance(item, Mapping) and evidence_id(item)
    }
    result: List[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(item_id: str) -> None:
        if not item_id or item_id in visited or item_id in visiting:
            return
        visiting.add(item_id)
        item = index.get(item_id)
        if item is None:
            visiting.remove(item_id)
            visited.add(item_id)
            return

        parents = _parent_ids(item)
        is_eligible_derived = (
            item_id in derived_ids and item.get("eligible_for_report") is True
        )
        may_cite_self = item_id in canonical_ids and (
            item_id not in derived_ids or is_eligible_derived
        )
        sources = resolver.sources_for_evidence(item) if may_cite_self else []

        if sources:
            result.append(item_id)
        else:
            for parent_id in parents:
                walk(parent_id)

        visiting.remove(item_id)
        visited.add(item_id)

    for candidate in candidate_ids:
        item_id = str(candidate).strip() if candidate is not None else ""
        walk(item_id)
    return list(dict.fromkeys(result))


def _related_sections_for_lineage(
    state: Mapping[str, Any], candidate_ids: Iterable[str]
) -> List[str]:
    index = _artifact_index(state)
    result: List[str] = []
    seen: set[str] = set()

    def walk(item_id: str) -> None:
        if item_id in seen:
            return
        seen.add(item_id)
        item = index.get(item_id)
        if item is None:
            return
        related = item.get("related_sections", [])
        result.extend(unique_strings(related))
        for parent_id in _parent_ids(item):
            walk(parent_id)

    for item_id in candidate_ids:
        walk(item_id)
    return list(dict.fromkeys(result))


def related_sections_for_lineage(
    state: Mapping[str, Any], candidate_ids: Iterable[str]
) -> List[str]:
    """Expose deterministic section lineage without granting write authority."""

    return _related_sections_for_lineage(state, candidate_ids)


def _plan_assignments(
    report_plan: Mapping[str, Any], chart_ids: set[str]
) -> Dict[str, str]:
    assignments: Dict[str, str] = {}
    for section in mapping_list(report_plan.get("sections", [])):
        section_id = str(section.get("section_id", "")).strip()
        if not section_id:
            continue
        for chart_id in unique_strings(section.get("figure_ids", [])):
            if chart_id in chart_ids:
                assignments.setdefault(chart_id, section_id)
    return assignments


def build_figure_manifest(
    state: Mapping[str, Any], report_plan: Mapping[str, Any] | None = None
) -> List[FigureManifestEntry]:
    """Bind each eligible chart to exactly one real report section.

    Assignment precedence is: validated report-plan proposal, explicit
    ``chart.section_id``, then the earliest outline section found through
    provenance. Charts without a render configuration or citation-authorized
    lineage are omitted from the publishable manifest.
    """

    report_plan = report_plan or {}
    outline = mapping_list(state.get("outline", []))
    section_ids = [str(section.get("id", "")).strip() for section in outline]
    section_ids = [section_id for section_id in section_ids if section_id]
    section_set = set(section_ids)
    section_rank = {section_id: index for index, section_id in enumerate(section_ids)}

    chart_records: List[tuple[int, str, Mapping[str, Any]]] = []
    seen_chart_ids: set[str] = set()
    for index, chart in enumerate(mapping_list(state.get("charts", []))):
        chart_id = str(chart.get("id", "")).strip()
        if (
            not chart_id
            or not _SAFE_ID.fullmatch(chart_id)
            or chart_id in seen_chart_ids
        ):
            continue
        seen_chart_ids.add(chart_id)
        chart_records.append((index, chart_id, chart))

    chart_ids = {chart_id for _, chart_id, _ in chart_records}
    planned = _plan_assignments(report_plan, chart_ids)
    candidates: List[tuple[int, int, str, Mapping[str, Any], List[str]]] = []

    for chart_index, chart_id, chart in chart_records:
        if (
            chart.get("eligible_for_report") is not True
            or not safe_text(chart.get("title"))
            or not has_valid_chart_render_config(chart)
            or not has_authorized_chart_data(state, chart)
            or not figure_metadata_numbers_authorized(state, chart)
        ):
            continue
        direct_lineage = _parent_ids(chart)
        evidence_ids = flatten_citation_evidence_ids(state, direct_lineage)
        if not direct_lineage or not evidence_ids:
            continue

        related = unique_strings(chart.get("related_sections", []))
        related.extend(_related_sections_for_lineage(state, direct_lineage))
        valid_related = {item for item in related if item in section_set}
        if not valid_related:
            continue

        section_id = planned.get(chart_id, "")
        if section_id not in valid_related:
            explicit = str(chart.get("section_id", "")).strip()
            section_id = explicit if explicit in valid_related else ""
        if not section_id:
            section_id = min(valid_related, key=section_rank.__getitem__)
        if not section_id:
            continue
        candidates.append(
            (section_rank[section_id], chart_index, section_id, chart, evidence_ids)
        )

    candidates.sort(key=lambda item: (item[0], item[1], str(item[3].get("id"))))
    manifest: List[FigureManifestEntry] = []
    for order, (_, _, section_id, chart, evidence_ids) in enumerate(candidates, 1):
        chart_id = str(chart["id"])
        caption = safe_text(
            chart.get("caption") or chart.get("subtitle") or chart.get("title"),
            limit=500,
        )
        caption = _URL.sub("", caption).strip()
        manifest.append(
            {
                "figure_id": stable_id("figure", {"chart_id": chart_id}),
                "chart_id": chart_id,
                "section_id": section_id,
                "order": order,
                "title": safe_text(chart.get("title"), limit=240),
                "caption": caption,
                "purpose": safe_text(chart.get("purpose"), limit=500),
                "input_evidence_ids": evidence_ids,
                "chart_type": safe_text(
                    chart.get("type") or chart.get("chart_type"), limit=64
                ),
                "eligible_for_report": True,
            }
        )
    return manifest


def chart_map(state: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Return approved chart objects keyed by ID for event/frontend binding."""

    result: Dict[str, Dict[str, Any]] = {}
    for chart in mapping_list(state.get("charts", [])):
        chart_id = str(chart.get("id", "")).strip()
        if chart_id and chart_id not in result:
            result[chart_id] = dict(chart)
    return result
