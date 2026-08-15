"""Bounded Writer V2 report-composition pipeline."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping

from ..quality_pipeline import CitationResolver, artifact_digest, transition_issue
from ..state import ResearchPhase, ResearchState
from ..transition_generator import refresh_transitions
from ..transition_layer import (
    adjacent_section_pairs,
    prune_non_adjacent_transitions,
    transition_key,
)
from .composer import DeterministicReportComposer
from .figure_binding import build_figure_manifest, chart_map
from .global_editor import GlobalEditor
from .models import mapping_list, safe_text, stable_id, unique_strings
from .narrative_planner import NarrativePlanner
from .section_packet import SectionPacketBuilder
from .section_writer import EvidenceScopedSectionWriter, NumericAuthorityViolation
from .synthesis import build_research_synthesis
from .validators import (
    RAW_URL,
    factual_numeric_tokens,
    reportable_numeric_tokens,
    validate_section_markers,
)


_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_EVIDENCE_MARKER = re.compile(
    r"\[\[evidence:[^\]]+\]\]|\[evidence:[^\]]+\]"
)
_CHART_MARKER = re.compile(r"\[\[chart:[^\]]+\]\]")


class ReportPipeline:
    """One global plan, one editorial pass, and scoped section writes only."""

    COMPONENTS_PROMPT = """你为已完成全局编辑和局部修订的研究报告生成发布组件。

## 研究问题
{query}

## 最终 report plan 与 hypothesis synthesis
{report_plan}

## 最终章节正文（引用 URL 已隐藏，章节不得改写）
{sections}

## 全报告唯一可引用 evidence ID
{allowed_evidence_ids}

请综合生成执行摘要、核心结论和展望。执行摘要要说明最强结论、主要不确定性及
对用户问题最重要的 implication；结论不能只是章节标题复读。

最后的权限边界：不得创建数字、URL、来源或 evidence ID；事实引用只能写
[[evidence:真实ID]]；不得输出 chart marker 或改写章节正文。

只输出 JSON：
{{
  "executive_summary": {{"content": "..."}},
  "conclusions": {{"items": ["..."]}},
  "outlook": {{"content": "..."}}
}}"""

    DEFAULTS: Dict[str, Any] = {
        "draft_sections": dict,
        "references": list,
        "section_contexts": dict,
        "section_provenance": dict,
        "report_components": dict,
        "report_transitions": dict,
        "evidence_gaps": list,
        "new_evidence_ids": list,
        "derived_artifacts": list,
        "insight_records": list,
        "report_plan": dict,
        "report_plan_digest": str,
        "report_editorial_actions": list,
        "figure_manifest": list,
        "report_section_summaries": dict,
        "report_composition_metadata": dict,
    }

    def __init__(self, llm_owner: Any, context_builder: Any = None):
        self.owner = llm_owner
        self.packet_builder = SectionPacketBuilder(context_builder)
        self.section_writer = EvidenceScopedSectionWriter(llm_owner)

    @classmethod
    def ensure_state(cls, state: MutableMapping[str, Any]) -> None:
        """Backfill Writer V2 fields for legacy checkpoints."""
        for key, factory in cls.DEFAULTS.items():
            if key not in state or state[key] is None:
                state[key] = factory()

    @staticmethod
    def _outline_by_id(state: Mapping[str, Any]) -> Dict[str, Mapping[str, Any]]:
        return {
            str(item.get("id")): item
            for item in mapping_list(state.get("outline", []))
            if item.get("id")
        }

    def _cancelled(self, state: MutableMapping[str, Any]) -> bool:
        if state.get("cancelled"):
            return True
        # Lightweight unit-test owners do not have the real LLM client and
        # therefore are not running inside the production graph boundary.
        if not hasattr(self.owner, "client"):
            return False
        session_id = str(state.get("session_id", ""))
        if not session_id:
            return False
        try:
            from ..cancellation import is_research_cancelled

            cancelled = is_research_cancelled(session_id)
        except Exception:
            cancelled = False
        if cancelled:
            state["cancelled"] = True
        return cancelled

    def _emit(self, state: ResearchState, event_type: str, payload: Any) -> None:
        self.owner.add_message(state, event_type, payload)

    async def _prepare_plan(
        self, state: ResearchState, *, call_model: bool
    ) -> tuple[Dict[str, Any], Dict[str, Any]]:
        synthesis = build_research_synthesis(state)
        if call_model and not self._cancelled(state):
            try:
                response = await self.owner.call_llm(
                    system_prompt=NarrativePlanner.SYSTEM_PROMPT,
                    user_prompt=NarrativePlanner.build_prompt(synthesis),
                    json_mode=True,
                    temperature=0.2,
                    max_tokens=10000,
                )
            except Exception as exc:
                logger = getattr(self.owner, "logger", None)
                if logger:
                    logger.warning(
                        "Narrative planning failed; using fallback: %s", exc
                    )
                response = None
            if self._cancelled(state):
                existing = state.get("report_plan", {})
                existing = existing if isinstance(existing, Mapping) else {}
                return dict(synthesis), dict(
                    existing or NarrativePlanner.fallback(synthesis)
                )
            plan = NarrativePlanner.resolve(response, synthesis)
        else:
            plan = NarrativePlanner.fallback(synthesis)
        state["report_plan"] = dict(plan)
        state["report_plan_digest"] = str(plan.get("digest", ""))
        state["figure_manifest"] = build_figure_manifest(state, plan)
        self._emit(
            state,
            "report_plan",
            {
                "version": plan.get("version"),
                "thesis": plan.get("thesis", ""),
                "narrative_arc": plan.get("narrative_arc", []),
                "sections": plan.get("sections", []),
                "hypothesis_synthesis": plan.get(
                    "hypothesis_synthesis", []
                ),
                "digest": state["report_plan_digest"],
                "planning_mode": plan.get("planning_mode", ""),
            },
        )
        self._emit_figure_manifest(state)
        return dict(synthesis), dict(plan)

    def _emit_figure_manifest(self, state: ResearchState) -> None:
        approved_ids = {
            str(item.get("chart_id"))
            for item in state.get("figure_manifest", [])
            if isinstance(item, Mapping)
            and item.get("eligible_for_report") is True
        }
        charts = [
            chart
            for chart_id, chart in chart_map(state).items()
            if chart_id in approved_ids
        ]
        self._emit(
            state,
            "report_figure_manifest",
            {
                "figure_manifest": state.get("figure_manifest", []),
                "charts": charts,
            },
        )

    @staticmethod
    def _compact_packet(packet: Mapping[str, Any]) -> Dict[str, Any]:
        evidence = packet.get("evidence", {})
        return {
            "section": packet.get("section", {}),
            "narrative": packet.get("narrative", {}),
            "hypotheses": [
                {
                    "hypothesis_id": item.get("hypothesis_id"),
                    "status": item.get("status"),
                    "supporting_fact_ids": item.get(
                        "supporting_fact_ids", []
                    ),
                    "refuting_fact_ids": item.get(
                        "refuting_fact_ids", []
                    ),
                }
                for item in mapping_list(packet.get("hypotheses", []))
            ],
            "allowed_evidence_ids": list(
                packet.get("allowed_evidence_ids", [])
            ),
            "allowed_chart_ids": list(packet.get("allowed_chart_ids", [])),
            "evidence_counts": {
                key: len(mapping_list(value))
                for key, value in evidence.items()
            }
            if isinstance(evidence, Mapping)
            else {},
            "adjacent_context": packet.get("adjacent_context", {}),
            "evidence_gaps": packet.get("evidence_gaps", []),
        }

    @staticmethod
    def _summary_text(
        content: str, supplied: str = "", key_points: Iterable[str] = ()
    ) -> str:
        candidate = supplied.strip() if isinstance(supplied, str) else ""
        if not candidate:
            candidate = "；".join(
                str(item).strip()
                for item in key_points
                if str(item).strip()
            )
        if not candidate:
            candidate = content
        candidate = _MARKDOWN_LINK.sub(r"\1", candidate)
        candidate = _EVIDENCE_MARKER.sub("", candidate)
        candidate = _CHART_MARKER.sub("", candidate)
        candidate = RAW_URL.sub("", candidate)
        candidate = re.sub(r"[#*_>]+", "", candidate)
        return safe_text(candidate, limit=1000)

    def _record_section_result(
        self,
        state: ResearchState,
        section: MutableMapping[str, Any],
        packet: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> None:
        section_id = str(section.get("id", ""))
        content = str(result.get("content", ""))
        state["draft_sections"][section_id] = content
        state["section_provenance"][section_id] = {
            "evidence_ids": list(result.get("used_evidence_ids", [])),
            "source_ids": list(result.get("source_ids", [])),
            "figure_ids": list(result.get("used_chart_ids", [])),
            "gap_ids": [
                str(item.get("id"))
                for item in mapping_list(packet.get("evidence_gaps", []))
                if item.get("id")
            ],
            "content_sha256": artifact_digest(content),
            "iteration": state.get("iteration", 0),
            "validation": {
                "invalid_evidence_ids": result.get(
                    "invalid_evidence_ids", []
                ),
                "invalid_chart_ids": result.get("invalid_chart_ids", []),
                "removed_urls": result.get("removed_urls", []),
                "unsupported_numeric_tokens": result.get(
                    "unsupported_numeric_tokens", []
                ),
            },
        }
        clean_key_points = [
            self._summary_text("", str(item))
            for item in result.get("key_points", [])
            if isinstance(item, str) and self._summary_text("", item)
        ]
        state["report_section_summaries"][section_id] = {
            "summary": self._summary_text(
                content,
                str(result.get("section_summary", "")),
                result.get("key_points", []),
            ),
            "key_points": clean_key_points,
            "evidence_ids": list(result.get("used_evidence_ids", [])),
            "figure_ids": list(result.get("used_chart_ids", [])),
            "content_sha256": artifact_digest(content),
        }
        section["status"] = "drafted"
        self._emit(
            state,
            "section_content",
            {
                "agent": getattr(self.owner, "name", "LeadWriter"),
                "section_id": section_id,
                "section_title": section.get("title"),
                "content": content,
                "word_count": len(content),
                "key_points": list(result.get("key_points", [])),
                "figure_ids": list(result.get("used_chart_ids", [])),
            },
        )

    def _record_gap_section(
        self,
        state: ResearchState,
        section: MutableMapping[str, Any],
        packet: Mapping[str, Any],
    ) -> Dict[str, Any]:
        content = (
            "当前未检索到与本章节明确关联且可追溯的证据，"
            "因此暂不形成事实性结论；该证据缺口已进入后续质量审核与补充研究链路。"
        )
        result = {
            "content": content,
            "used_evidence_ids": [],
            "source_ids": [],
            "used_chart_ids": [],
            "key_points": [],
            "section_summary": content,
            "addressed_issue_ids": [],
        }
        self._record_section_result(
            state,
            section,
            packet,
            result,
        )
        return result

    def _record_numeric_validation_gap(
        self,
        state: ResearchState,
        section: MutableMapping[str, Any],
        packet: Mapping[str, Any],
        violation: NumericAuthorityViolation,
    ) -> Dict[str, Any]:
        section_id = str(section.get("id", ""))
        gap = {
            "id": stable_id(
                "gap",
                {
                    "section_id": section_id,
                    "reason": "unsupported_numeric_tokens",
                },
            ),
            "section_id": section_id,
            "section_title": safe_text(section.get("title"), limit=240),
            "missing": "Generated prose failed scoped numeric evidence validation",
            "status": "OPEN",
            "iteration": state.get("iteration", 0),
        }
        if not any(
            isinstance(item, Mapping) and item.get("id") == gap["id"]
            for item in state.setdefault("evidence_gaps", [])
        ):
            state["evidence_gaps"].append(gap)
        packet_with_gap = dict(packet)
        packet_with_gap["evidence_gaps"] = [
            *mapping_list(packet.get("evidence_gaps", [])),
            gap,
        ]
        content = (
            "本章节生成结果包含无法由本章可追溯证据验证的数值表述，"
            "因此未发布该结果；该验证缺口已进入后续质量审核链路。"
        )
        result = {
            "content": content,
            "used_evidence_ids": [],
            "source_ids": [],
            "used_chart_ids": [],
            "key_points": [],
            "section_summary": content,
            "addressed_issue_ids": [],
            "unsupported_numeric_tokens": list(violation.tokens),
        }
        self._record_section_result(state, section, packet_with_gap, result)
        return result

    async def write_section(
        self,
        state: ResearchState,
        section: MutableMapping[str, Any],
        *,
        report_plan: Mapping[str, Any] | None = None,
        rewrite: bool = False,
        actions: Iterable[Mapping[str, Any]] = (),
    ) -> Dict[str, Any] | None:
        self.ensure_state(state)
        plan = (
            report_plan
            if isinstance(report_plan, Mapping)
            else state.get("report_plan", {})
        )
        if not isinstance(plan, Mapping) or not plan.get("sections"):
            _, plan = await self._prepare_plan(state, call_model=False)
        manifest = build_figure_manifest(state, plan)
        state["figure_manifest"] = manifest
        section_id = str(section.get("id", ""))
        original = (
            state["draft_sections"].get(section_id) if rewrite else None
        )
        packet = self.packet_builder.build(
            state,
            section,
            plan,
            manifest,
            original_content=original,
            editorial_actions=actions,
        )
        state["section_contexts"][section_id] = self._compact_packet(packet)
        if not packet.get("allowed_evidence_ids"):
            if not rewrite:
                self._record_gap_section(state, section, packet)
            elif packet.get("editorial_actions"):
                result = self._record_gap_section(state, section, packet)
                result["addressed_issue_ids"] = [
                    str(action.get("action_id"))
                    for action in mapping_list(
                        packet.get("editorial_actions", [])
                    )
                    if action.get("source") == "critic"
                ]
                return result
            return None
        try:
            result = await self.section_writer.write(
                state, packet, rewrite=rewrite
            )
        except NumericAuthorityViolation as exc:
            if rewrite:
                return None
            return self._record_numeric_validation_gap(
                state, section, packet, exc
            )
        except Exception as exc:
            state.setdefault("errors", []).append(
                f"Writer V2 section {section_id} failed: {exc}"
            )
            logger = getattr(self.owner, "logger", None)
            if logger:
                logger.warning(
                    "Section %s generation failed: %s", section_id, exc
                )
            return None
        if self._cancelled(state):
            return None
        if result:
            self._record_section_result(state, section, packet, result)
        return result

    def _packets_for_editor(
        self, state: ResearchState, plan: Mapping[str, Any]
    ) -> Dict[str, Dict[str, Any]]:
        packets: Dict[str, Dict[str, Any]] = {}
        for section in mapping_list(state.get("outline", [])):
            section_id = str(section.get("id", ""))
            if section_id not in state.get("draft_sections", {}):
                continue
            packet = self.packet_builder.build(
                state, section, plan, state.get("figure_manifest", [])
            )
            packets[section_id] = dict(packet)
            state["section_contexts"][section_id] = self._compact_packet(
                packet
            )
        return packets

    async def _global_actions(
        self,
        state: ResearchState,
        plan: Mapping[str, Any],
        packets: Mapping[str, Mapping[str, Any]],
        *,
        critic_issues: Iterable[Mapping[str, Any]] = (),
    ) -> List[Dict[str, Any]]:
        prompt = GlobalEditor.build_prompt(
            report_plan=plan,
            draft_sections=state.get("draft_sections", {}),
            section_summaries=state.get("report_section_summaries", {}),
            section_provenance=state.get("section_provenance", {}),
            figure_manifest=state.get("figure_manifest", []),
            hypothesis_synthesis=plan.get("hypothesis_synthesis", []),
        )
        issues = [
            dict(item)
            for item in critic_issues
            if isinstance(item, Mapping)
        ]
        if issues:
            prompt += (
                "\n\nOpen Critic issues to route into scoped actions:\n"
                + json.dumps(
                    issues, ensure_ascii=False, separators=(",", ":")
                )
            )
        try:
            response = await self.owner.call_llm(
                system_prompt=GlobalEditor.SYSTEM_PROMPT,
                user_prompt=prompt,
                json_mode=True,
                temperature=0.2,
                max_tokens=7000,
            )
            parsed = self.owner.parse_json_response(response) or {}
        except Exception as exc:
            logger = getattr(self.owner, "logger", None)
            if logger:
                logger.warning(
                    "Global editor failed; keeping drafts: %s", exc
                )
            parsed = {}
        if self._cancelled(state):
            return []
        return [
            dict(item)
            for item in GlobalEditor.resolve(
                parsed,
                report_plan=plan,
                draft_sections=state.get("draft_sections", {}),
                section_packets=packets,
                figure_manifest=state.get("figure_manifest", []),
            )
        ]

    @staticmethod
    def _critic_actions(
        issues: Iterable[Mapping[str, Any]],
        packets: Mapping[str, Mapping[str, Any]],
    ) -> List[Dict[str, Any]]:
        type_map = {
            "logic_error": "resolve_contradiction",
            "hallucination": "remove_unsupported_claim",
            "missing_source": "strengthen_claim",
            "bias": "align_purpose",
            "outdated": "clarify_uncertainty",
            "incomplete": "strengthen_claim",
        }
        actions = []
        for issue in issues:
            target = str(issue.get("target_section", ""))
            if target not in packets:
                continue
            instruction = " ".join(
                str(value).strip()
                for value in (
                    issue.get("description"),
                    issue.get("suggestion"),
                )
                if str(value or "").strip()
            )
            instruction = RAW_URL.sub("", instruction)
            if not instruction:
                continue
            actions.append(
                {
                    "action_id": str(
                        issue.get("id")
                        or stable_id(
                            "edit",
                            {
                                "target": target,
                                "instruction": instruction,
                            },
                        )
                    ),
                    "target_section": target,
                    "type": type_map.get(
                        str(issue.get("issue_type")), "align_purpose"
                    ),
                    "priority": str(issue.get("severity", "major")),
                    "instruction": instruction,
                    "related_claim_ids": [],
                    "allowed_evidence_ids": list(
                        packets[target].get("allowed_evidence_ids", [])
                    ),
                    "source": "critic",
                }
            )
        return actions

    @staticmethod
    def _new_evidence_targets(
        state: Mapping[str, Any],
        packets: Mapping[str, Mapping[str, Any]],
    ) -> Dict[str, List[str]]:
        new_ids = {str(item) for item in state.get("new_evidence_ids", [])}
        result: Dict[str, List[str]] = {}
        for section_id, packet in packets.items():
            relevant = [
                item_id
                for item_id in packet.get("allowed_evidence_ids", [])
                if item_id in new_ids
            ]
            if relevant:
                result[section_id] = relevant
        return result

    @staticmethod
    def _route_new_hypothesis_evidence(
        state: MutableMapping[str, Any],
        report_plan: Mapping[str, Any],
    ) -> None:
        """Attach globally returned facts only to already planned hypothesis sections."""
        sections_by_hypothesis: Dict[str, List[str]] = {}
        for section in mapping_list(report_plan.get("sections", [])):
            section_id = str(section.get("section_id", ""))
            if not section_id:
                continue
            for claim in mapping_list(section.get("planned_claims", [])):
                for hypothesis_id in claim.get("hypothesis_ids", []) or []:
                    sections_by_hypothesis.setdefault(
                        str(hypothesis_id), []
                    ).append(section_id)
        new_ids = {str(item) for item in state.get("new_evidence_ids", [])}
        outline_ids = {
            str(item.get("id"))
            for item in mapping_list(state.get("outline", []))
            if item.get("id")
        }
        for fact in state.get("facts", []) or []:
            if not isinstance(fact, MutableMapping):
                continue
            if str(fact.get("id")) not in new_ids:
                continue
            hypothesis_id = str(fact.get("related_hypothesis", ""))
            routed = [
                section_id
                for section_id in sections_by_hypothesis.get(
                    hypothesis_id, []
                )
                if section_id in outline_ids
            ]
            if not routed:
                continue
            existing = [
                str(item)
                for item in fact.get("related_sections", []) or []
                if str(item) in outline_ids
            ]
            fact["related_sections"] = list(
                dict.fromkeys(existing + routed)
            )

    @staticmethod
    def _new_evidence_actions(
        targets: Mapping[str, Iterable[str]]
    ) -> List[Dict[str, Any]]:
        actions = []
        for section_id, ids in targets.items():
            item_ids = list(ids)
            actions.append(
                {
                    "action_id": stable_id(
                        "edit",
                        {"target": section_id, "new_ids": item_ids},
                    ),
                    "target_section": section_id,
                    "type": "strengthen_claim",
                    "priority": "major",
                    "instruction": (
                        "Incorporate the newly retrieved evidence only where "
                        "it materially changes or strengthens this section."
                    ),
                    "related_claim_ids": [],
                    "allowed_evidence_ids": item_ids,
                    "source": "re_research",
                }
            )
        return actions

    @staticmethod
    def _hypothesis_statuses(plan: Mapping[str, Any]) -> Dict[str, str]:
        return {
            str(item.get("hypothesis_id")): str(
                item.get("status", "")
            ).upper()
            for item in mapping_list(plan.get("hypothesis_synthesis", []))
            if item.get("hypothesis_id")
        }

    @staticmethod
    def _current_hypothesis_statuses(
        state: Mapping[str, Any],
    ) -> Dict[str, str]:
        return {
            str(item.get("id")): str(
                item.get("status", "unverified")
            ).upper()
            for item in mapping_list(state.get("hypotheses", []))
            if item.get("id")
        }

    @classmethod
    def _plan_refresh_reasons(
        cls,
        state: Mapping[str, Any],
        old_plan: Mapping[str, Any],
    ) -> List[str]:
        """Detect structural plan impact without delegating authority to an LLM."""
        reasons: List[str] = []
        outline_ids = [
            str(item.get("id"))
            for item in mapping_list(state.get("outline", []))
            if item.get("id")
        ]
        planned_ids = [
            str(item.get("section_id"))
            for item in mapping_list(old_plan.get("sections", []))
            if item.get("section_id")
        ]
        if outline_ids != planned_ids:
            reasons.append("outline_structure_changed")
        if cls._hypothesis_statuses(old_plan) != cls._current_hypothesis_statuses(
            state
        ):
            reasons.append("hypothesis_outcome_changed")

        key_hypotheses = set(cls._hypothesis_statuses(old_plan))
        key_hypotheses.update(
            str(item)
            for item in old_plan.get("conclusion_focus", []) or []
            if str(item) in cls._hypothesis_statuses(old_plan)
        )
        new_ids = {str(item) for item in state.get("new_evidence_ids", [])}
        if new_ids and key_hypotheses:
            for fact in mapping_list(state.get("facts", [])):
                if (
                    str(fact.get("id")) in new_ids
                    and str(fact.get("related_hypothesis", ""))
                    in key_hypotheses
                ):
                    reasons.append("key_hypothesis_evidence_changed")
                    break

        if any(
            str(issue.get("target_section", "")) == "global"
            and issue.get("status", "OPEN") == "OPEN"
            and str(issue.get("severity", "")) == "critical"
            and issue.get("requires_new_search") is not True
            and str(issue.get("issue_type", ""))
            in {"logic_error", "incomplete"}
            for issue in mapping_list(state.get("critic_feedback", []))
        ):
            reasons.append("critical_global_structure_issue")
        return list(dict.fromkeys(reasons))

    @staticmethod
    def _changed_plan_sections(
        old_plan: Mapping[str, Any], new_plan: Mapping[str, Any]
    ) -> List[str]:
        old_sections = {
            str(item.get("section_id")): item
            for item in mapping_list(old_plan.get("sections", []))
            if item.get("section_id")
        }
        new_sections = {
            str(item.get("section_id")): item
            for item in mapping_list(new_plan.get("sections", []))
            if item.get("section_id")
        }
        return [
            section_id
            for section_id, section_plan in new_sections.items()
            if old_sections.get(section_id) != section_plan
        ]

    @classmethod
    def _changed_hypothesis_sections(
        cls,
        state: Mapping[str, Any],
        old_plan: Mapping[str, Any],
        new_plan: Mapping[str, Any],
    ) -> List[str]:
        previous = cls._hypothesis_statuses(old_plan)
        current = cls._current_hypothesis_statuses(state)
        changed_ids = {
            hypothesis_id
            for hypothesis_id in set(previous) | set(current)
            if previous.get(hypothesis_id) != current.get(hypothesis_id)
        }
        outline_order = [
            str(item.get("id"))
            for item in mapping_list(state.get("outline", []))
            if item.get("id")
        ]
        outline_ids = set(outline_order)
        targets: set[str] = set()
        changed_fact_ids: set[str] = set()

        for plan in (old_plan, new_plan):
            for hypothesis in mapping_list(
                plan.get("hypothesis_synthesis", [])
            ):
                if str(hypothesis.get("hypothesis_id", "")) in changed_ids:
                    changed_fact_ids.update(
                        unique_strings(hypothesis.get("evidence_ids", []))
                    )
            for section in mapping_list(plan.get("sections", [])):
                section_id = str(section.get("section_id", ""))
                if section_id not in outline_ids:
                    continue
                claims = mapping_list(section.get("planned_claims", []))
                if any(
                    changed_ids.intersection(
                        unique_strings(claim.get("hypothesis_ids", []))
                    )
                    for claim in claims
                ):
                    targets.add(section_id)

        for hypothesis in mapping_list(state.get("hypotheses", [])):
            if str(hypothesis.get("id", "")) not in changed_ids:
                continue
            changed_fact_ids.update(
                unique_strings(hypothesis.get("supporting_fact_ids", []))
            )
            changed_fact_ids.update(
                unique_strings(hypothesis.get("refuting_fact_ids", []))
            )

        facts = mapping_list(state.get("facts", []))
        for fact in facts:
            fact_id = str(fact.get("id", "")).strip()
            if (
                fact_id
                and str(fact.get("related_hypothesis", "")) in changed_ids
            ):
                changed_fact_ids.add(fact_id)

        # A validated plan may legally omit claim.hypothesis_ids. Fall back to
        # canonical fact lineage and validated claim evidence scope rather than
        # widening the rewrite to every section.
        for fact in facts:
            if str(fact.get("id", "")).strip() not in changed_fact_ids:
                continue
            targets.update(
                section_id
                for section_id in unique_strings(
                    fact.get("related_sections", [])
                )
                if section_id in outline_ids
            )
        for plan in (old_plan, new_plan):
            for section in mapping_list(plan.get("sections", [])):
                section_id = str(section.get("section_id", ""))
                if section_id not in outline_ids:
                    continue
                section_evidence = {
                    evidence_id
                    for claim in mapping_list(
                        section.get("planned_claims", [])
                    )
                    for evidence_id in unique_strings(
                        claim.get("evidence_ids", [])
                    )
                }
                if changed_fact_ids.intersection(section_evidence):
                    targets.add(section_id)

        return [
            section_id
            for section_id in outline_order
            if section_id in targets
        ]

    @staticmethod
    def _plan_refresh_actions(
        section_ids: Iterable[str],
        packets: Mapping[str, Mapping[str, Any]],
    ) -> List[Dict[str, Any]]:
        return [
            {
                "action_id": stable_id(
                    "edit", {"target": section_id, "source": "plan_refresh"}
                ),
                "target_section": section_id,
                "type": "align_purpose",
                "priority": "major",
                "instruction": (
                    "Realign this section with the refreshed report plan and "
                    "hypothesis outcome while preserving supported analysis."
                ),
                "related_claim_ids": [],
                "allowed_evidence_ids": list(
                    packets[section_id].get("allowed_evidence_ids", [])
                ),
                "source": "plan_refresh",
            }
            for section_id in section_ids
            if section_id in packets
        ]

    @staticmethod
    def _actions_by_section(
        actions: Iterable[Mapping[str, Any]]
    ) -> Dict[str, List[Dict[str, Any]]]:
        result: Dict[str, List[Dict[str, Any]]] = {}
        seen = set()
        for action in actions:
            section_id = str(action.get("target_section", ""))
            action_id = str(action.get("action_id", ""))
            fingerprint = (section_id, action_id)
            if not section_id or fingerprint in seen:
                continue
            seen.add(fingerprint)
            result.setdefault(section_id, []).append(dict(action))
        return result

    @staticmethod
    def _adjacent_keys_for_sections(
        state: Mapping[str, Any], section_ids: Iterable[str]
    ) -> set[str]:
        targets = set(section_ids)
        return {
            transition_key(
                str(left.get("id")), str(right.get("id"))
            )
            for left, right in adjacent_section_pairs(state)
            if str(left.get("id")) in targets
            or str(right.get("id")) in targets
        }

    @staticmethod
    def _bridge_keys(
        state: Mapping[str, Any], actions: Iterable[Mapping[str, Any]]
    ) -> set[str]:
        pairs = list(adjacent_section_pairs(state))
        result = set()
        for action in actions:
            if action.get("type") != "strengthen_bridge":
                continue
            target = str(action.get("target_section", ""))
            previous = next(
                (
                    pair
                    for pair in pairs
                    if str(pair[1].get("id")) == target
                ),
                None,
            )
            following = next(
                (
                    pair
                    for pair in pairs
                    if str(pair[0].get("id")) == target
                ),
                None,
            )
            pair = previous or following
            if pair:
                result.add(
                    transition_key(
                        str(pair[0].get("id")),
                        str(pair[1].get("id")),
                    )
                )
        return result

    async def _refresh_fallback_transitions(
        self,
        state: ResearchState,
        *,
        changed_sections: Iterable[str],
        actions: Iterable[Mapping[str, Any]],
        transition_issues: Mapping[
            str, List[MutableMapping[str, Any]]
        ],
        legacy_keys: set[str],
    ) -> None:
        prune_non_adjacent_transitions(state)
        changed_keys = self._adjacent_keys_for_sections(
            state, changed_sections
        )
        explicit = self._bridge_keys(state, actions) | set(
            transition_issues
        )
        fallback_keys = explicit | (changed_keys & legacy_keys)
        for key in changed_keys - fallback_keys:
            state.get("report_transitions", {}).pop(key, None)
        generated = set()
        if fallback_keys:
            generated = await refresh_transitions(
                self.owner,
                state,
                force_keys=fallback_keys,
                only_keys=fallback_keys,
            )
        for key, issues in transition_issues.items():
            if key not in generated:
                continue
            for issue in issues:
                transition_issue(
                    issue,
                    "ADDRESSED",
                    "LeadWriter",
                    f"Regenerated transition {key}",
                )

    async def _generate_components(self, state: ResearchState) -> None:
        sections = []
        for section in mapping_list(state.get("outline", [])):
            section_id = str(section.get("id", ""))
            content = state.get("draft_sections", {}).get(section_id, "")
            if not content:
                continue
            redacted = _MARKDOWN_LINK.sub(r"\1", str(content))
            redacted = RAW_URL.sub("", redacted)
            sections.append(
                {
                    "section_id": section_id,
                    "title": section.get("title", ""),
                    "content": redacted,
                }
            )
        allowed_ids = list(
            dict.fromkeys(
                item_id
                for provenance in state.get(
                    "section_provenance", {}
                ).values()
                if isinstance(provenance, Mapping)
                for item_id in provenance.get("evidence_ids", [])
            )
        )
        if not sections:
            state["report_components"] = {}
            return
        try:
            response = await self.owner.call_llm(
                system_prompt=(
                    "你只生成最终报告组件，不改写章节；"
                    "所有事实仍受 evidence ID 约束。"
                ),
                user_prompt=self.COMPONENTS_PROMPT.format(
                    query=state.get("query", ""),
                    report_plan=json.dumps(
                        state.get("report_plan", {}),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    sections=json.dumps(
                        sections,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    allowed_evidence_ids=json.dumps(
                        allowed_ids, ensure_ascii=False
                    ),
                ),
                json_mode=True,
                temperature=0.2,
                max_tokens=6500,
            )
            result = self.owner.parse_json_response(response) or {}
        except Exception as exc:
            logger = getattr(self.owner, "logger", None)
            if logger:
                logger.warning(
                    "Report component generation failed: %s", exc
                )
            result = {}
        if self._cancelled(state):
            return
        if not isinstance(result, Mapping):
            result = {}

        resolver = CitationResolver(state)
        numeric_authority: set[str] = set()
        for item_id in allowed_ids:
            item = resolver.evidence_by_id(item_id)
            if item is not None:
                numeric_authority.update(reportable_numeric_tokens(item))

        def render(value: Any) -> tuple[str, List[str]]:
            validation = validate_section_markers(
                str(value or ""),
                allowed_evidence_ids=allowed_ids,
                allowed_chart_ids=[],
            )
            if not factual_numeric_tokens(validation["content"]).issubset(
                numeric_authority
            ):
                return "", []
            return (
                validation["content"],
                validation["used_evidence_ids"],
            )

        components: Dict[str, Any] = {}
        summary = result.get("executive_summary", {})
        if isinstance(summary, Mapping):
            content, ids = render(summary.get("content", ""))
            if content:
                components["executive_summary"] = {
                    "content": content,
                    "evidence_ids": ids,
                }
        conclusions = result.get("conclusions", {})
        if isinstance(conclusions, Mapping):
            items = []
            ids: List[str] = []
            raw_items = conclusions.get("items", [])
            raw_items = raw_items if isinstance(raw_items, list) else []
            for item in raw_items:
                if not isinstance(item, str):
                    continue
                content, item_ids = render(item)
                if content:
                    items.append(content)
                    ids.extend(item_ids)
            if items:
                components["conclusions"] = {
                    "items": items,
                    "evidence_ids": list(dict.fromkeys(ids)),
                }
        outlook = result.get("outlook", {})
        if isinstance(outlook, Mapping):
            content, ids = render(outlook.get("content", ""))
            if content:
                components["outlook"] = {
                    "content": content,
                    "evidence_ids": ids,
                }
        state["report_components"] = components

    def _compose_and_emit(
        self,
        state: ResearchState,
        *,
        changed_sections: Iterable[str] = (),
        synthesis_digest: str = "",
        plan_refresh_reasons: Iterable[str] = (),
        synthesis_changed: bool = False,
    ) -> None:
        DeterministicReportComposer.compose(
            state, report_plan=state.get("report_plan", {})
        )
        metadata = state.setdefault(
            "report_composition_metadata", {}
        )
        metadata.update(
            {
                "research_synthesis_digest": synthesis_digest,
                "editorial_passes": 1,
                "rewritten_section_ids": list(
                    dict.fromkeys(changed_sections)
                ),
                "hypothesis_statuses": (
                    self._current_hypothesis_statuses(state)
                ),
                "plan_refresh_reasons": list(plan_refresh_reasons),
                "synthesis_changed": synthesis_changed,
            }
        )
        self._emit_figure_manifest(state)
        components = state.get("report_components", {})
        self._emit(
            state,
            "report_draft",
            {
                "agent": getattr(
                    self.owner, "name", "LeadWriter"
                ),
                "content": state.get("final_report", ""),
                "executive_summary": components.get(
                    "executive_summary", {}
                ).get("content", ""),
                "conclusions": components.get(
                    "conclusions", {}
                ).get("items", []),
                "word_count": len(state.get("final_report", "")),
                "references_count": len(state.get("references", [])),
                "figure_manifest": state.get("figure_manifest", []),
                "charts": state.get("charts", []),
                "report_plan_digest": state.get(
                    "report_plan_digest", ""
                ),
            },
        )

    async def write_report(
        self, state: ResearchState
    ) -> ResearchState:
        self.ensure_state(state)
        self._emit(
            state,
            "research_step",
            {
                "step_id": "step_writing_v2",
                "step_type": "writing",
                "title": "内容生成",
                "subtitle": "全局叙事规划与证据约束写作",
                "status": "running",
                "stats": {
                    "sections_count": len(state.get("outline", []))
                },
            },
        )
        synthesis, plan = await self._prepare_plan(
            state, call_model=True
        )
        if self._cancelled(state):
            return state
        for section in mapping_list(state.get("outline", [])):
            if self._cancelled(state):
                return state
            section_id = str(section.get("id", ""))
            if (
                section.get("status") in {"final", "drafted"}
                and state.get("draft_sections", {}).get(section_id)
            ):
                continue
            await self.write_section(
                state, section, report_plan=plan
            )

        if self._cancelled(state):
            return state

        packets = self._packets_for_editor(state, plan)
        actions = await self._global_actions(state, plan, packets)
        if self._cancelled(state):
            return state
        state["report_editorial_actions"] = actions
        self._emit(
            state,
            "report_editing",
            {
                "actions_count": len(actions),
                "target_sections": list(
                    dict.fromkeys(
                        item.get("target_section")
                        for item in actions
                    )
                ),
            },
        )
        legacy_keys = set(state.get("report_transitions", {}))
        changed: List[str] = []
        for section_id, section_actions in (
            self._actions_by_section(actions).items()
        ):
            if self._cancelled(state):
                return state
            section = self._outline_by_id(state).get(section_id)
            if not isinstance(section, MutableMapping):
                continue
            if await self.write_section(
                state,
                section,
                report_plan=plan,
                rewrite=True,
                actions=section_actions,
            ):
                changed.append(section_id)
        if self._cancelled(state):
            return state
        await self._refresh_fallback_transitions(
            state,
            changed_sections=changed,
            actions=actions,
            transition_issues={},
            legacy_keys=legacy_keys,
        )
        if self._cancelled(state):
            return state
        await self._generate_components(state)
        if self._cancelled(state):
            return state
        self._compose_and_emit(
            state,
            changed_sections=changed,
            synthesis_digest=str(synthesis.get("digest", "")),
        )
        self._emit(
            state,
            "research_step",
            {
                "step_type": "writing",
                "title": "内容生成",
                "subtitle": "全局叙事规划与证据约束写作",
                "status": "completed",
                "stats": {
                    "sections_count": len(
                        state.get("outline", [])
                    ),
                    "word_count": len(
                        state.get("final_report", "")
                    ),
                    "references_count": len(
                        state.get("references", [])
                    ),
                    "figures_count": len(
                        state.get("figure_manifest", [])
                    ),
                },
            },
        )
        state["phase"] = ResearchPhase.REVIEWING.value
        return state

    async def revise_report(
        self, state: ResearchState
    ) -> ResearchState:
        self.ensure_state(state)
        old_plan = state.get("report_plan", {})
        old_plan = (
            old_plan if isinstance(old_plan, Mapping) else {}
        )
        if old_plan:
            self._route_new_hypothesis_evidence(state, old_plan)
        current_synthesis = build_research_synthesis(state)
        previous_synthesis_digest = str(
            state.get("report_composition_metadata", {}).get(
                "research_synthesis_digest", ""
            )
        )
        synthesis_changed = bool(previous_synthesis_digest) and (
            previous_synthesis_digest != str(current_synthesis.get("digest", ""))
        )
        refresh_reasons = (
            self._plan_refresh_reasons(state, old_plan) if old_plan else []
        )
        plan_refreshed = bool(old_plan and refresh_reasons)
        if not old_plan or plan_refreshed:
            synthesis, plan = await self._prepare_plan(
                state, call_model=plan_refreshed
            )
        else:
            synthesis = build_research_synthesis(state)
            plan = dict(old_plan)
            state["figure_manifest"] = build_figure_manifest(
                state, plan
            )
            self._emit_figure_manifest(state)
        if self._cancelled(state):
            return state

        active = [
            issue
            for issue in state.get("critic_feedback", [])
            if issue.get("status", "OPEN") == "OPEN"
        ]
        transition_issues: Dict[
            str, List[MutableMapping[str, Any]]
        ] = {}
        section_issues = []
        for issue in active:
            target = str(
                issue.get("target_section") or "global"
            )
            if target.startswith("transition:"):
                transition_issues.setdefault(
                    target.removeprefix("transition:"), []
                ).append(issue)
            else:
                section_issues.append(issue)

        packets = self._packets_for_editor(state, plan)
        editor_actions = await self._global_actions(
            state,
            plan,
            packets,
            critic_issues=section_issues,
        )
        if self._cancelled(state):
            return state
        actions = (
            self._critic_actions(section_issues, packets)
            + self._new_evidence_actions(
                self._new_evidence_targets(state, packets)
            )
            + self._plan_refresh_actions(
                list(
                    dict.fromkeys(
                        self._changed_plan_sections(old_plan, plan)
                        + self._changed_hypothesis_sections(
                            state, old_plan, plan
                        )
                    )
                )
                if plan_refreshed
                else [],
                packets,
            )
            + editor_actions
        )
        state["report_editorial_actions"] = actions
        self._emit(
            state,
            "report_editing",
            {
                "actions_count": len(actions),
                "target_sections": list(
                    dict.fromkeys(
                        item.get("target_section")
                        for item in actions
                    )
                ),
                "plan_refreshed": plan_refreshed,
                "plan_refresh_reasons": refresh_reasons,
                "synthesis_changed": synthesis_changed,
            },
        )
        legacy_keys = set(state.get("report_transitions", {}))
        changed: List[str] = []
        for section_id, section_actions in (
            self._actions_by_section(actions).items()
        ):
            if self._cancelled(state):
                return state
            section = self._outline_by_id(state).get(section_id)
            if not isinstance(section, MutableMapping):
                continue
            result = await self.write_section(
                state,
                section,
                report_plan=plan,
                rewrite=True,
                actions=section_actions,
            )
            if not result:
                continue
            changed.append(section_id)
            routed_issue_ids = {
                str(action.get("action_id"))
                for action in section_actions
                if action.get("source") == "critic"
            }
            attempted = (
                set(result.get("addressed_issue_ids", []))
                & routed_issue_ids
            )
            for issue in active:
                if str(issue.get("id")) in attempted:
                    transition_issue(
                        issue,
                        "ADDRESSED",
                        "LeadWriter",
                        (
                            "Targeted revision of section "
                            f"{section_id}"
                        ),
                    )

        if self._cancelled(state):
            return state
        await self._refresh_fallback_transitions(
            state,
            changed_sections=changed,
            actions=actions,
            transition_issues=transition_issues,
            legacy_keys=legacy_keys,
        )
        if self._cancelled(state):
            return state
        await self._generate_components(state)
        if self._cancelled(state):
            return state
        self._compose_and_emit(
            state,
            changed_sections=changed,
            synthesis_digest=str(synthesis.get("digest", "")),
            plan_refresh_reasons=refresh_reasons,
            synthesis_changed=synthesis_changed,
        )
        state["new_evidence_ids"] = []
        self._emit(
            state,
            "revision_complete",
            {
                "agent": getattr(
                    self.owner, "name", "LeadWriter"
                ),
                "changed_sections": changed,
                "addressed_issues": [
                    issue.get("id")
                    for issue in active
                    if issue.get("status") == "ADDRESSED"
                ],
                "plan_refreshed": plan_refreshed,
            },
        )
        state["phase"] = ResearchPhase.REVIEWING.value
        return state
