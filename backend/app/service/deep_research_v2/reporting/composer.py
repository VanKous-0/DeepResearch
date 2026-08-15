"""Deterministic Writer V2 composer facade."""

from __future__ import annotations

from typing import Any, Dict, Mapping, MutableMapping

from ..quality_pipeline import artifact_digest, assemble_report
from .figure_binding import build_figure_manifest
from .models import canonical_digest, mapping_list


class DeterministicReportComposer:
    """Validate figures, delegate canonical citation binding, and record digests.

    This wrapper never calls an LLM and never rewrites a section body. The
    existing ``assemble_report`` remains the canonical citation/reference and
    transition-aware byte composer.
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
