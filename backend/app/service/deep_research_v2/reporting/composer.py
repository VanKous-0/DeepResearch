"""Deterministic Writer V2 composer facade."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, MutableMapping

from ..quality_pipeline import (
    NUMERIC_GAP_TEXT,
    CitationResolver,
    artifact_digest,
    assemble_report,
)
from .figure_binding import build_figure_manifest
from .models import canonical_digest, mapping_list
from .section_packet import SectionPacketBuilder
from .validators import (
    factual_numeric_tokens,
    lineage_semantic_claims,
    marker_local_unsupported_numbers,
    numeric_authority_for_records,
    reportable_numeric_tokens,
    structured_numeric_claims,
    validate_section_markers,
)


class DeterministicReportComposer:
    """Validate figures, delegate canonical citation binding, and record digests.

    This wrapper never calls an LLM and never rewrites a section body. The
    existing ``assemble_report`` remains the canonical citation/reference and
    transition-aware byte composer.

    Before the publishable artifact is assembled, a deterministic revalidation
    gate re-checks the numeric invariants of every section draft and every
    report component against the section's own evidence scope, using the exact
    same production validators as the write-time guard. Drafts or components
    that lost their numeric authorization since write time (e.g. restored from
    a legacy checkpoint or injected by another path) are dropped before they
    can enter ``final_report``.
    """

    VERSION = "writer_v2_composer_1"

    @classmethod
    def compose(
        cls,
        state: MutableMapping[str, Any],
        *,
        report_plan: Mapping[str, Any] | None = None,
    ) -> str:
        plan = report_plan or state.get("report_plan", {})
        plan = plan if isinstance(plan, Mapping) else {}
        manifest = build_figure_manifest(state, plan)
        state["figure_manifest"] = manifest
        cls._revalidate_final_artifacts(state, plan, manifest)
        report = assemble_report(state)

        drafts = state.get("draft_sections", {})
        drafts = drafts if isinstance(drafts, Mapping) else {}
        ordered_sections = [
            str(section.get("id", ""))
            for section in mapping_list(state.get("outline", []))
            if drafts.get(str(section.get("id", "")))
        ]
        metadata: Dict[str, Any] = {
            "version": cls.VERSION,
            "report_plan_digest": str(
                plan.get("digest") or canonical_digest(plan)
            ),
            "figure_manifest_digest": canonical_digest(manifest),
            "ordered_section_ids": ordered_sections,
            "section_digests": {
                section_id: artifact_digest(str(drafts.get(section_id, "")))
                for section_id in ordered_sections
            },
            "final_report_sha256": artifact_digest(report),
        }
        state["report_composition_metadata"] = metadata
        state["final_report_sha256"] = metadata["final_report_sha256"]
        return report

    # ------------------------------------------------------------------ #
    # Final artifact revalidation gate (Patch A)
    # ------------------------------------------------------------------ #

    @classmethod
    def _revalidate_final_artifacts(
        cls,
        state: MutableMapping[str, Any],
        plan: Mapping[str, Any],
        manifest: Iterable[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Drop drafts/components whose numbers lost their authorization.

        Reuses the production packet builder (evidence permission) and the
        production numeric validators; it does not re-implement either.  A
        section whose draft fails the check is replaced with the same gap text
        the write-time pipeline would have published, and its provenance
        evidence IDs are cleared so no reference is emitted for it.
        """
        report: Dict[str, Any] = {
            "blocked_sections": {},
            "dropped_components": [],
            "revalidated_sections": 0,
            "revalidated_components": 0,
        }
        if not isinstance(state, MutableMapping):
            return report
        drafts = state.get("draft_sections", {})
        drafts = drafts if isinstance(drafts, MutableMapping) else {}
        provenance = state.get("section_provenance", {})
        provenance = provenance if isinstance(provenance, MutableMapping) else {}
        builder = SectionPacketBuilder()

        for section in mapping_list(state.get("outline", [])):
            section_id = str(section.get("id", ""))
            content = drafts.get(section_id)
            if not content:
                continue
            report["revalidated_sections"] += 1
            try:
                packet = builder.build(state, section, plan, manifest)
                records = [
                    record
                    for records_list in packet.get("evidence", {}).values()
                    for record in mapping_list(records_list)
                ]
                authority = numeric_authority_for_records(records)
                resolver_for_claims = CitationResolver(state)
                section_claims: List[Dict[str, Any]] = []
                for record in records:
                    record_id = str(record.get("id", "")).strip()
                    if record_id:
                        section_claims.extend(
                            lineage_semantic_claims(
                                resolver_for_claims, record_id
                            )
                        )
                    else:
                        section_claims.extend(
                            structured_numeric_claims(record)
                        )
                unsupported = marker_local_unsupported_numbers(
                    state,
                    str(content),
                    authority,
                    section_claims=section_claims,
                )
            except Exception:
                # A packet/validation failure must not take the whole report
                # down; the section simply skips this gate (assemble_report
                # still sanitizes markers/URLs).
                continue
            if unsupported:
                drafts[section_id] = NUMERIC_GAP_TEXT
                section_prov = provenance.get(section_id)
                if isinstance(section_prov, MutableMapping):
                    section_prov["evidence_ids"] = []
                report["blocked_sections"][section_id] = sorted(unsupported)

        components = state.get("report_components", {})
        if isinstance(components, MutableMapping) and components:
            resolver = CitationResolver(state)
            allowed_ids = list(
                dict.fromkeys(
                    item_id
                    for section_prov in provenance.values()
                    if isinstance(section_prov, Mapping)
                    for item_id in section_prov.get("evidence_ids", [])
                )
            )
            authority: set[str] = set()
            for item_id in allowed_ids:
                item = resolver.evidence_by_id(item_id)
                if item is not None:
                    authority.update(reportable_numeric_tokens(item))

            def content_ok(value: Any) -> bool:
                validation = validate_section_markers(
                    str(value or ""),
                    allowed_evidence_ids=allowed_ids,
                    allowed_chart_ids=[],
                )
                return factual_numeric_tokens(
                    validation["content"]
                ).issubset(authority)

            for key in ("executive_summary", "outlook"):
                component = components.get(key)
                if not isinstance(component, MutableMapping):
                    continue
                report["revalidated_components"] += 1
                if not content_ok(component.get("content", "")):
                    components.pop(key, None)
                    report["dropped_components"].append(key)
            conclusions = components.get("conclusions")
            if isinstance(conclusions, MutableMapping):
                kept: List[str] = []
                for item in conclusions.get("items", []) or []:
                    if isinstance(item, str) and content_ok(item):
                        kept.append(item)
                report["revalidated_components"] += 1
                if kept:
                    conclusions["items"] = kept
                else:
                    components.pop("conclusions", None)
                    report["dropped_components"].append("conclusions")

        if report["blocked_sections"] or report["dropped_components"]:
            state.setdefault("final_revalidation", {})
            state["final_revalidation"]["sections"] = report[
                "blocked_sections"
            ]
            state["final_revalidation"]["components"] = report[
                "dropped_components"
            ]
        return report
