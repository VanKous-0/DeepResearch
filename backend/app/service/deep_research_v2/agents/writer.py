"""LeadWriter with deterministic evidence, citation and assembly boundaries."""

import json
import uuid
from typing import Any, Dict, Iterable, List

from .base import BaseAgent
from ..quality_pipeline import (
    CitationResolver,
    SectionContext,
    SectionContextBuilder,
    assemble_report,
    transition_issue,
)
from ..transition_generator import refresh_transitions
from ..state import ResearchPhase, ResearchState


class LeadWriter(BaseAgent):
    """Write evidence-scoped sections and assemble the final artifact."""

    SECTION_WRITING_PROMPT = """你是行业研究报告作者。

## 研究主题
{query}

## 当前章节
- ID: {section_id}
- 标题: {section_title}
- 描述: {section_description}
- 类型: {section_type}

## 仅可使用的证据
{evidence}

## 图表
{charts}

## 硬性规则
1. 只能基于上面列出的 evidence ID 陈述事实；证据不足时明确说明。
2. 不得创造 evidence ID、URL、来源名称或数据。
3. 不要输出 URL。需要行内引用时只写 [[evidence:真实ID]]，程序会绑定真实来源。
4. 不要重复章节标题。
5. 输出 500-1000 字 Markdown 正文。

输出 JSON：
{{
  "content": "章节正文",
  "used_evidence_ids": ["实际使用的 evidence ID"],
  "key_points": ["核心要点"],
  "suggested_improvements": ["仍缺少的信息"]
}}"""

    COMPONENTS_PROMPT = """你负责为一份已经定稿的章节正文生成短组件。

## 研究主题
{query}

## 已定稿章节（不得改写这些章节）
{sections_content}

## 可引用 evidence ID
{evidence_ids}

只生成执行摘要、核心结论和未来展望。不得生成 URL 或 source metadata，不得声称
超出章节正文的事实。需要引用时只写 [[evidence:真实ID]]。

输出 JSON：
{{
  "executive_summary": {{
    "content": "执行摘要",
    "used_evidence_ids": ["ID"]
  }},
  "conclusions": {{
    "items": ["核心结论"],
    "used_evidence_ids": ["ID"]
  }},
  "outlook": {{
    "content": "未来展望",
    "used_evidence_ids": ["ID"]
  }}
}}"""

    REVISION_PROMPT = """你是研究报告修订编辑，只能修订指定章节。

## 目标章节
- ID: {section_id}
- 标题: {section_title}

## 当前章节正文
{original_content}

## 待处理 issue
{feedback}

## 本章节可用证据
{evidence}

## 本轮、针对这些 issue 新增的证据 ID
{new_evidence_ids}

## 硬性规则
1. 只返回本章节修订后的完整正文，不得改写其他章节。
2. 只能使用所列 evidence ID，不得创造 ID、URL 或 source metadata。
3. 引用只写 [[evidence:真实ID]]，URL 由程序绑定。
4. addressed_issue_ids 仅表示已尝试处理；最终是否解决由 Critic 判定。

输出 JSON：
{{
  "revised_content": "修订后的目标章节正文",
  "used_evidence_ids": ["该正文使用的全部 evidence ID"],
  "addressed_issue_ids": ["已尝试处理的 issue ID"],
  "changes_made": ["修改说明"],
  "unable_to_address": ["无法处理的 issue ID 与原因"]
}}"""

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

    @staticmethod
    def _ensure_state(state: ResearchState) -> None:
        defaults = {
            "draft_sections": {},
            "references": [],
            "section_contexts": {},
            "section_provenance": {},
            "report_components": {},
            "report_transitions": {},
            "evidence_gaps": [],
            "new_evidence_ids": [],
            "derived_artifacts": [],
            "insight_records": [],
        }
        for key, default in defaults.items():
            state.setdefault(key, default)

    async def process(self, state: ResearchState) -> ResearchState:
        self._ensure_state(state)
        if state["phase"] == ResearchPhase.REVISING.value:
            return await self._revise_report(state)
        if state["phase"] == ResearchPhase.WRITING.value:
            if state.get("draft_sections") and state.get("new_evidence_ids"):
                return await self._revise_report(state)
            return await self._write_report(state)
        return state

    async def _write_report(self, state: ResearchState) -> ResearchState:
        self.add_message(
            state,
            "research_step",
            {
                "step_id": f"step_writing_{uuid.uuid4().hex[:8]}",
                "step_type": "writing",
                "title": "内容生成",
                "subtitle": "撰写研究报告",
                "status": "running",
                "stats": {"sections_count": len(state["outline"]), "word_count": 0},
            },
        )
        for section in state["outline"]:
            if section.get("status") not in ["final", "drafted"]:
                await self._write_section(state, section)

        await refresh_transitions(self, state)
        await self._generate_report_components(state)
        self._assemble_and_emit(state)
        self.add_message(
            state,
            "research_step",
            {
                "step_type": "writing",
                "title": "内容生成",
                "subtitle": "撰写研究报告",
                "status": "completed",
                "stats": {
                    "sections_count": len(state["outline"]),
                    "word_count": len(state.get("final_report", "")),
                    "references_count": len(state.get("references", [])),
                },
            },
        )
        state["phase"] = ResearchPhase.REVIEWING.value
        return state

    @staticmethod
    def _evidence_payload(context: SectionContext) -> str:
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
                    "content": item.get("content")
                    or item.get("name")
                    or item.get("description")
                    or item.get("output"),
                    "value": item.get("value"),
                    "unit": item.get("unit"),
                    "year": item.get("year"),
                    "source_name": item.get("source_name") or item.get("source"),
                    "credibility": item.get("credibility_score")
                    or item.get("confidence"),
                    "semantic_validation": item.get("semantic_validation"),
                }
                records.append(
                    {key: value for key, value in record.items() if value is not None}
                )
        return json.dumps(records, ensure_ascii=False, indent=2)

    async def _write_section(
        self, state: ResearchState, section: Dict[str, Any]
    ) -> None:
        section_id = str(section["id"])
        context = self.context_builder.build(state, section)
        state["section_contexts"][section_id] = context.to_dict()

        if context.gaps:
            content = (
                "当前未检索到与本章节明确关联且可追溯的证据，"
                "因此暂不形成事实性结论；该证据缺口已进入后续质量审核与补充研究链路。"
            )
            state["draft_sections"][section_id] = content
            state["section_provenance"][section_id] = {
                "evidence_ids": [],
                "source_ids": [],
                "gap_ids": [gap["id"] for gap in context.gaps],
                "iteration": state.get("iteration", 0),
            }
            section["status"] = "drafted"
            self._emit_section_content(state, section, content, [])
            return

        prompt = self.SECTION_WRITING_PROMPT.format(
            query=state["query"],
            section_id=section_id,
            section_title=section.get("title", ""),
            section_description=section.get("description", ""),
            section_type=section.get("section_type", "mixed"),
            evidence=self._evidence_payload(context),
            charts=json.dumps(
                [
                    {"id": item.get("id"), "title": item.get("title")}
                    for item in context.charts
                ],
                ensure_ascii=False,
            ),
        )
        response = await self.call_llm(
            system_prompt="你只能使用明确提供的 evidence ID 撰写行业研究章节。",
            user_prompt=prompt,
            json_mode=True,
            temperature=0.3,
            max_tokens=16000,
        )
        result = self.parse_json_response(response)
        if not result or not result.get("content"):
            return

        resolver = CitationResolver(state)
        used_ids = resolver.validate_evidence_ids(
            result.get("used_evidence_ids", []), context.evidence_ids
        )
        content = resolver.render_markers(result["content"], context.evidence_ids)
        state["draft_sections"][section_id] = content
        state["section_provenance"][section_id] = {
            "evidence_ids": used_ids,
            "source_ids": [
                source["id"]
                for item_id in used_ids
                if (item := resolver.evidence_by_id(item_id))
                and (source := resolver.source_for_evidence(item))
            ],
            "gap_ids": [],
            "iteration": state.get("iteration", 0),
        }
        section["status"] = "drafted"
        self._emit_section_content(
            state, section, content, result.get("key_points", [])
        )

    def _emit_section_content(
        self,
        state: ResearchState,
        section: Dict[str, Any],
        content: str,
        key_points: Iterable[str],
    ) -> None:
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

    async def _generate_report_components(self, state: ResearchState) -> None:
        sections = []
        for section in state["outline"]:
            content = state["draft_sections"].get(str(section["id"]), "")
            if content:
                sections.append(f"## {section.get('title')}\n{content}")
        allowed_ids = list(
            dict.fromkeys(
                item_id
                for value in state["section_provenance"].values()
                for item_id in value.get("evidence_ids", [])
            )
        )
        if not sections:
            state["report_components"] = {}
            return
        response = await self.call_llm(
            system_prompt="你只生成报告的摘要、结论和展望，不重写章节正文。",
            user_prompt=self.COMPONENTS_PROMPT.format(
                query=state["query"],
                sections_content="\n\n".join(sections),
                evidence_ids=json.dumps(allowed_ids, ensure_ascii=False),
            ),
            json_mode=True,
            temperature=0.2,
            max_tokens=6000,
        )
        result = self.parse_json_response(response) or {}
        resolver = CitationResolver(state)
        components: Dict[str, Any] = {}
        for key in ("executive_summary", "conclusions", "outlook"):
            raw = result.get(key, {})
            if not isinstance(raw, dict):
                continue
            ids = resolver.validate_evidence_ids(
                raw.get("used_evidence_ids", []), allowed_ids
            )
            if key == "conclusions":
                items = [
                    resolver.render_markers(str(item), allowed_ids)
                    for item in raw.get("items", [])
                ]
                components[key] = {"items": items, "evidence_ids": ids}
            else:
                components[key] = {
                    "content": resolver.render_markers(
                        str(raw.get("content", "")), allowed_ids
                    ),
                    "evidence_ids": ids,
                }
        state["report_components"] = components

    def _assemble_and_emit(self, state: ResearchState) -> None:
        assemble_report(state)
        components = state.get("report_components", {})
        self.add_message(
            state,
            "report_draft",
            {
                "agent": self.name,
                "content": state["final_report"],
                "executive_summary": components.get("executive_summary", {}).get(
                    "content", ""
                ),
                "conclusions": components.get("conclusions", {}).get("items", []),
                "word_count": len(state["final_report"]),
                "references_count": len(state["references"]),
            },
        )

    async def _revise_report(self, state: ResearchState) -> ResearchState:
        active = [
            issue
            for issue in state.get("critic_feedback", [])
            if issue.get("status", "OPEN") == "OPEN"
        ]
        by_section: Dict[str, List[Dict[str, Any]]] = {}
        transition_issues: Dict[str, List[Dict[str, Any]]] = {}
        for issue in active:
            target = str(issue.get("target_section") or "global")
            if target.startswith("transition:"):
                key = target.removeprefix("transition:")
                transition_issues.setdefault(key, []).append(issue)
            elif target.lower() not in {"global", "全局"}:
                by_section.setdefault(target, []).append(issue)

        changed_sections: List[str] = []
        new_ids = set(state.get("new_evidence_ids", []))
        resolver = CitationResolver(state)
        for section_id, issues in by_section.items():
            section = next(
                (
                    item
                    for item in state["outline"]
                    if str(item.get("id")) == section_id
                ),
                None,
            )
            if not section or section_id not in state["draft_sections"]:
                continue
            context = self.context_builder.build(state, section)
            state["section_contexts"][section_id] = context.to_dict()
            issue_ids = {issue["id"] for issue in issues}
            relevant_new_ids = [
                item_id
                for item_id in context.evidence_ids
                if item_id in new_ids
                and issue_ids.intersection(
                    set(
                        (resolver.evidence_by_id(item_id) or {})
                        .get("metadata", {})
                        .get("trigger_issue_ids", [])
                    )
                )
            ]
            response = await self.call_llm(
                system_prompt="你只修订明确指定的单个章节。",
                user_prompt=self.REVISION_PROMPT.format(
                    section_id=section_id,
                    section_title=section.get("title", ""),
                    original_content=state["draft_sections"][section_id],
                    feedback=json.dumps(issues, ensure_ascii=False, indent=2),
                    evidence=self._evidence_payload(context),
                    new_evidence_ids=json.dumps(
                        relevant_new_ids, ensure_ascii=False
                    ),
                ),
                json_mode=True,
                temperature=0.2,
                max_tokens=16000,
            )
            result = self.parse_json_response(response) or {}
            if not result.get("revised_content"):
                continue
            used_ids = resolver.validate_evidence_ids(
                result.get("used_evidence_ids", []), context.evidence_ids
            )
            state["draft_sections"][section_id] = resolver.render_markers(
                result["revised_content"], context.evidence_ids
            )
            state["section_provenance"][section_id] = {
                "evidence_ids": used_ids,
                "source_ids": [
                    source["id"]
                    for item_id in used_ids
                    if (item := resolver.evidence_by_id(item_id))
                    and (source := resolver.source_for_evidence(item))
                ],
                "gap_ids": [gap["id"] for gap in context.gaps],
                "iteration": state.get("iteration", 0),
            }
            attempted_ids = set(result.get("addressed_issue_ids", []))
            for issue in issues:
                if issue["id"] in attempted_ids:
                    transition_issue(
                        issue,
                        "ADDRESSED",
                        "LeadWriter",
                        f"Targeted revision of section {section_id}",
                    )
            changed_sections.append(section_id)

        generated_transitions = await refresh_transitions(
            self, state, force_keys=set(transition_issues)
        )
        for key, issues in transition_issues.items():
            if key in generated_transitions:
                for issue in issues:
                    transition_issue(
                        issue,
                        "ADDRESSED",
                        "LeadWriter",
                        f"Regenerated transition {key}",
                    )
        await self._generate_report_components(state)
        self._assemble_and_emit(state)
        state["new_evidence_ids"] = []
        self.add_message(
            state,
            "revision_complete",
            {
                "agent": self.name,
                "changed_sections": changed_sections,
                "addressed_issues": [
                    issue["id"]
                    for issue in active
                    if issue.get("status") == "ADDRESSED"
                ],
            },
        )
        state["phase"] = ResearchPhase.REVIEWING.value
        return state
