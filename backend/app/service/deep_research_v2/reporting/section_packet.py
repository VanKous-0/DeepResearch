"""Evidence-scoped runtime packets for initial and targeted section writing."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, MutableMapping

from ..quality_pipeline import CitationResolver, SectionContextBuilder, evidence_id
from .figure_binding import chart_map, has_valid_chart_render_config
from .models import (
    EditorialAction,
    SectionPacket,
    mapping_list,
    safe_text,
    stable_id,
    unique_strings,
)


_STATUS = {
    "supported": "SUPPORTED",
    "refuted": "REFUTED",
    "contested": "CONTESTED",
    "unverified": "UNVERIFIED",
}


def _section_plan(
    report_plan: Mapping[str, Any], section_id: str
) -> Mapping[str, Any]:
    return next(
        (
            item
            for item in mapping_list(report_plan.get("sections", []))
            if str(item.get("section_id", "")) == section_id
        ),
        {},
    )


def _evidence_record(
    item: Mapping[str, Any], kind: str, resolver: CitationResolver
) -> Dict[str, Any]:
    """Expose analytical content but never URL/source-locator write authority."""

    if kind == "fact":
        # Facts are the canonical research records, so their display metadata
        # may be retained. Analysis products inherit attribution exclusively
        # through their canonical-fact lineage below.
        source_name = safe_text(
            item.get("source_name") or item.get("source"), limit=300
        )
    else:
        inherited_sources = []
        for parent_id in unique_strings(item.get("input_evidence_ids", [])):
            inherited_sources.extend(
                resolver.sources_for_evidence(
                    resolver.evidence_by_id(parent_id)
                )
            )
        source_name = safe_text(
            "；".join(
                unique_strings(
                    [
                        source.get("institution")
                        for source in inherited_sources
                    ]
                )
            ),
            limit=300,
        )

    record: Dict[str, Any] = {
        "id": evidence_id(item),
        "kind": kind,
        "source_name": source_name,
        "related_sections": unique_strings(item.get("related_sections", [])),
        "input_evidence_ids": unique_strings(item.get("input_evidence_ids", [])),
    }
    content = safe_text(item.get("content"), limit=4000)
    label = safe_text(item.get("name") or item.get("metric"), limit=300)
    output = safe_text(item.get("output"), limit=4000)
    if content:
        record["content"] = content
    if label:
        record["label"] = label
    if output:
        record["output"] = output
    for key in (
        "value",
        "unit",
        "year",
        "data",
        "related_hypothesis",
        "hypothesis_stance",
        "evidence_strength",
        "semantic_validation",
        "artifact_type",
    ):
        if item.get(key) is not None:
            record[key] = item.get(key)
    return record


class SectionPacketBuilder:
    """Build a rich packet while retaining SectionContext's allowlist boundary."""

    def __init__(self, context_builder: SectionContextBuilder | None = None):
        self.context_builder = context_builder or SectionContextBuilder()

    @staticmethod
    def _record_gap(
        state: MutableMapping[str, Any], gap: Mapping[str, Any]
    ) -> None:
        gaps = state.setdefault("evidence_gaps", [])
        gap_id = str(gap.get("id", ""))
        if gap_id and not any(
            isinstance(item, Mapping) and str(item.get("id", "")) == gap_id
            for item in gaps
        ):
            gaps.append(dict(gap))

    @staticmethod
    def _hypothesis_context(
        state: Mapping[str, Any],
        plan: Mapping[str, Any],
        allowed_ids: set[str],
    ) -> List[Dict[str, Any]]:
        planned_hypotheses = {
            hypothesis_id
            for claim in mapping_list(plan.get("planned_claims", []))
            for hypothesis_id in unique_strings(claim.get("hypothesis_ids", []))
        }
        result = []
        for hypothesis in mapping_list(state.get("hypotheses", [])):
            hypothesis_id = str(hypothesis.get("id", "")).strip()
            support = [
                item_id
                for item_id in unique_strings(
                    hypothesis.get("supporting_fact_ids", [])
                )
                if item_id in allowed_ids
            ]
            refute = [
                item_id
                for item_id in unique_strings(
                    hypothesis.get("refuting_fact_ids", [])
                )
                if item_id in allowed_ids
            ]
            if hypothesis_id not in planned_hypotheses and not support and not refute:
                continue
            raw_status = str(hypothesis.get("status", "unverified")).lower()
            result.append(
                {
                    "hypothesis_id": hypothesis_id,
                    "content": safe_text(hypothesis.get("content"), limit=1200),
                    "status": _STATUS.get(raw_status, "UNVERIFIED"),
                    "supporting_fact_ids": support,
                    "refuting_fact_ids": refute,
                    "citation_authority": False,
                }
            )
        return result

    @staticmethod
    def _adjacent_context(
        state: Mapping[str, Any],
        report_plan: Mapping[str, Any],
        section_id: str,
    ) -> Dict[str, Any]:
        sections = mapping_list(report_plan.get("sections", []))
        position = next(
            (
                index
                for index, item in enumerate(sections)
                if str(item.get("section_id", "")) == section_id
            ),
            -1,
        )
        summaries = state.get("report_section_summaries", {})
        summaries = summaries if isinstance(summaries, Mapping) else {}
        previous = sections[position - 1] if position > 0 else None
        following = sections[position + 1] if 0 <= position < len(sections) - 1 else None
        previous_id = str(previous.get("section_id", "")) if previous else ""
        previous_summary = summaries.get(previous_id, "") if previous_id else ""
        if isinstance(previous_summary, Mapping):
            previous_summary = previous_summary.get("summary", "")
        return {
            "previous_section_id": previous_id,
            "previous_summary": safe_text(previous_summary, limit=1600),
            "bridge_objective": safe_text(
                _section_plan(report_plan, section_id).get("bridge_from_previous"),
                limit=800,
            ),
            "next_section_id": str(following.get("section_id", ""))
            if following
            else "",
            "next_section_purpose": safe_text(
                following.get("purpose") if following else "", limit=800
            ),
            "setup_for_next": safe_text(
                _section_plan(report_plan, section_id).get("setup_for_next"),
                limit=800,
            ),
        }

    def build(
        self,
        state: MutableMapping[str, Any],
        section: Mapping[str, Any],
        report_plan: Mapping[str, Any],
        figure_manifest: Iterable[Mapping[str, Any]],
        *,
        original_content: str | None = None,
        editorial_actions: Iterable[Mapping[str, Any]] = (),
    ) -> SectionPacket:
        section_id = str(section.get("id", "")).strip()
        plan = _section_plan(report_plan, section_id)
        context = self.context_builder.build(state, section)
        resolver = CitationResolver(state)
        authorized: List[str] = []

        def authorize(items: Iterable[Mapping[str, Any]], *, is_fact: bool) -> None:
            for item in items:
                item_id = evidence_id(item)
                if item_id and resolver.sources_for_evidence(
                    item, item_is_fact=is_fact, section_id=section_id
                ):
                    authorized.append(item_id)

        # Citation permission is granted by collection provenance: only facts
        # may originate sources, everything else inherits through lineage.
        # Resolving IDs first would let a non-fact artifact reuse a canonical
        # fact's authority when both collections share the same ID.
        authorize(context.facts, is_fact=True)
        for items in (
            context.data_points,
            context.insights,
            context.derived_artifacts,
        ):
            authorize(items, is_fact=False)
        authorized_evidence_ids = list(dict.fromkeys(authorized))
        allowed_ids = set(authorized_evidence_ids)

        claims = []
        gaps = [dict(gap) for gap in context.gaps]
        if not authorized_evidence_ids and not gaps:
            gap = {
                "id": stable_id(
                    "gap",
                    {
                        "section_id": section_id,
                        "reason": "no_citation_authorized_evidence",
                    },
                ),
                "section_id": section_id,
                "section_title": safe_text(section.get("title"), limit=240),
                "missing": (
                    "No section-related evidence can be resolved to a canonical "
                    "source"
                ),
                "status": "OPEN",
                "iteration": state.get("iteration", 0),
            }
            gaps.append(gap)
            self._record_gap(state, gap)
        for claim in mapping_list(plan.get("planned_claims", [])):
            raw_ids = unique_strings(claim.get("evidence_ids", []))
            scoped_ids = [item_id for item_id in raw_ids if item_id in allowed_ids]
            if not scoped_ids:
                gap = {
                    "id": stable_id(
                        "gap",
                        {
                            "section_id": section_id,
                            "claim_id": claim.get("claim_id", ""),
                            "reason": "planned_claim_out_of_scope",
                        },
                    ),
                    "section_id": section_id,
                    "claim_id": str(claim.get("claim_id", "")),
                    "missing": "Planned claim has no evidence in the current section allowlist",
                    "status": "OPEN",
                    "iteration": state.get("iteration", 0),
                }
                gaps.append(gap)
                self._record_gap(state, gap)
                continue
            claims.append(
                {
                    "claim_id": str(claim.get("claim_id", "")),
                    "claim": safe_text(claim.get("claim"), limit=1200),
                    "evidence_ids": scoped_ids,
                    "hypothesis_ids": unique_strings(
                        claim.get("hypothesis_ids", [])
                    ),
                }
            )

        charts = chart_map(state)
        figures = []
        for entry in figure_manifest:
            if not isinstance(entry, Mapping):
                continue
            if (
                str(entry.get("section_id", "")) != section_id
                or entry.get("eligible_for_report") is not True
            ):
                continue
            chart_id = str(entry.get("chart_id", ""))
            chart = charts.get(chart_id)
            if chart is None or not has_valid_chart_render_config(chart):
                continue
            scoped_figure_evidence = [
                item_id
                for item_id in unique_strings(entry.get("input_evidence_ids", []))
                if item_id in allowed_ids
            ]
            if not scoped_figure_evidence:
                continue
            figures.append(
                {
                    "figure_id": str(entry.get("figure_id", "")),
                    "chart_id": chart_id,
                    "title": safe_text(entry.get("title"), limit=240),
                    "caption": safe_text(entry.get("caption"), limit=500),
                    "purpose": safe_text(entry.get("purpose"), limit=500),
                    "chart_type": safe_text(entry.get("chart_type"), limit=64),
                    "input_evidence_ids": scoped_figure_evidence,
                    "render_config_exists": True,
                }
            )

        actions: List[EditorialAction] = [
            dict(action)  # type: ignore[misc]
            for action in editorial_actions
            if isinstance(action, Mapping)
            and str(action.get("target_section", "")) == section_id
        ]
        packet: Dict[str, Any] = {
            "section": {
                "id": section_id,
                "title": safe_text(section.get("title"), limit=240),
                "description": safe_text(section.get("description"), limit=1000),
                "purpose": safe_text(
                    plan.get("purpose") or section.get("description"), limit=1000
                ),
                "type": safe_text(section.get("section_type"), limit=32)
                or "mixed",
            },
            "narrative": {
                "key_questions": [
                    safe_text(value, limit=600)
                    for value in plan.get("key_questions", []) or []
                    if safe_text(value, limit=600)
                ],
                "planned_claims": claims,
                "must_cover": [
                    safe_text(value, limit=800)
                    for value in plan.get("must_cover", []) or []
                    if safe_text(value, limit=800)
                ],
                "avoid_repeating": [
                    safe_text(value, limit=800)
                    for value in plan.get("avoid_repeating", []) or []
                    if safe_text(value, limit=800)
                ],
                "bridge_from_previous": safe_text(
                    plan.get("bridge_from_previous"), limit=800
                ),
                "setup_for_next": safe_text(plan.get("setup_for_next"), limit=800),
            },
            "hypotheses": self._hypothesis_context(state, plan, allowed_ids),
            "evidence": {
                "facts": [
                    _evidence_record(item, "fact", resolver)
                    for item in context.facts
                    if evidence_id(item) in allowed_ids
                ],
                "data_points": [
                    _evidence_record(item, "data_point", resolver)
                    for item in context.data_points
                    if evidence_id(item) in allowed_ids
                ],
                "insights": [
                    _evidence_record(item, "insight", resolver)
                    for item in context.insights
                    if evidence_id(item) in allowed_ids
                ],
                "derived_artifacts": [
                    _evidence_record(item, "derived_artifact", resolver)
                    for item in context.derived_artifacts
                    if evidence_id(item) in allowed_ids
                ],
            },
            "figures": figures,
            "adjacent_context": self._adjacent_context(
                state, report_plan, section_id
            ),
            "evidence_gaps": gaps,
            "allowed_evidence_ids": authorized_evidence_ids,
            "allowed_chart_ids": [item["chart_id"] for item in figures],
        }
        if original_content is not None:
            packet["original_content"] = original_content
        if actions:
            packet["editorial_actions"] = actions
        return packet  # type: ignore[return-value]
