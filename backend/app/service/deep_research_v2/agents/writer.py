"""LangGraph-facing facade for the Writer V2 report pipeline."""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List

from .base import BaseAgent
from ..quality_pipeline import SectionContext, SectionContextBuilder
from ..reporting.pipeline import ReportPipeline
from ..state import ResearchPhase, ResearchState


class LeadWriter(BaseAgent):
    """Keep one graph node while delegating report-composition stages."""

    def __init__(
        self, llm_api_key: str, llm_base_url: str, model: str = "qwen-max"
    ):
        super().__init__(
            name="LeadWriter",
            role="首席笔杆",
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            model=model,
        )
        self.context_builder = SectionContextBuilder()
        self._report_pipeline = ReportPipeline(self, self.context_builder)

    @staticmethod
    def _ensure_state(state: ResearchState) -> None:
        ReportPipeline.ensure_state(state)

    def _pipeline(self) -> ReportPipeline:
        """Lazily support tests/legacy callers that construct via __new__."""
        pipeline = getattr(self, "_report_pipeline", None)
        if pipeline is None:
            context_builder = getattr(
                self, "context_builder", SectionContextBuilder()
            )
            pipeline = ReportPipeline(self, context_builder)
            self._report_pipeline = pipeline
        return pipeline

    async def process(self, state: ResearchState) -> ResearchState:
        self._ensure_state(state)
        if state.get("phase") == ResearchPhase.REVISING.value:
            return await self._revise_report(state)
        if state.get("phase") == ResearchPhase.WRITING.value:
            if state.get("draft_sections") and state.get(
                "new_evidence_ids"
            ):
                return await self._revise_report(state)
            return await self._write_report(state)
        return state

    async def _write_report(self, state: ResearchState) -> ResearchState:
        return await self._pipeline().write_report(state)

    async def _write_section(
        self, state: ResearchState, section: Dict[str, Any]
    ) -> None:
        await self._pipeline().write_section(state, section)

    async def _generate_report_components(
        self, state: ResearchState
    ) -> None:
        await self._pipeline()._generate_components(state)

    def _assemble_and_emit(self, state: ResearchState) -> None:
        self._pipeline()._compose_and_emit(state)

    async def _revise_report(self, state: ResearchState) -> ResearchState:
        return await self._pipeline().revise_report(state)

    @staticmethod
    def _evidence_payload(context: SectionContext) -> str:
        """Compatibility helper for callers inspecting the old prompt payload."""
        records: List[Dict[str, Any]] = []
        for kind, items in (
            ("fact", context.facts),
            ("data_point", context.data_points),
            ("insight", context.insights),
            ("derived_artifact", context.derived_artifacts),
        ):
            for item in items:
                record = {
                    "id": item.get("id") or item.get("evidence_id"),
                    "kind": kind,
                    "content": (
                        item.get("content")
                        or item.get("name")
                        or item.get("description")
                        or item.get("output")
                    ),
                    "value": item.get("value"),
                    "unit": item.get("unit"),
                    "year": item.get("year"),
                    "source_name": (
                        item.get("source_name") or item.get("source")
                    ),
                    "credibility": (
                        item.get("credibility_score")
                        or item.get("confidence")
                    ),
                    "semantic_validation": item.get(
                        "semantic_validation"
                    ),
                }
                records.append(
                    {
                        key: value
                        for key, value in record.items()
                        if value is not None
                    }
                )
        return json.dumps(records, ensure_ascii=False, indent=2)

    def _emit_section_content(
        self,
        state: ResearchState,
        section: Dict[str, Any],
        content: str,
        key_points: Iterable[str],
    ) -> None:
        """Legacy event helper retained for compatible direct callers."""
        self.add_message(
            state,
            "section_content",
            {
                "agent": self.name,
                "section_id": section["id"],
                "section_title": section.get("title"),
                "content": content,
                "word_count": len(content),
                "key_points": list(key_points),
            },
        )
