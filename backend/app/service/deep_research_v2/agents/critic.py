"""CriticMaster reviewing the complete publishable artifact."""

import json
import re
from typing import Any, Dict, Iterable, List, Mapping, MutableMapping, Tuple

from .base import BaseAgent
from ..quality_pipeline import (
    CitationResolver,
    SectionContextBuilder,
    assemble_report,
    artifact_digest,
    evidence_id,
    issue_fingerprint,
    normalize_issue_text,
    standalone_chart_markers,
    transition_issue,
)
from ..state import ResearchPhase, ResearchState
from ..transition_layer import (
    adjacent_section_pairs,
    current_transition_content,
    transition_key,
    transition_unit_id,
)


class CriticMaster(BaseAgent):
    """Section-complete internal consistency reviewer and issue owner."""

    REVIEW_CHUNK_CHARS = 12000

    UNIT_REVIEW_PROMPT = """你是严格的报告质量审核员。你正在执行的是
“报告 claim 与内部已知 evidence 的一致性检查”，不是重新抓取原始网页的外部事实核查。

## 研究问题
{query}

## 审核单元
- ID: {unit_id}
- 标题: {unit_title}
- Artifact type: {artifact_type}
- 分块: {chunk_index}/{chunk_count}

## 待审核原文
{content}

## 本单元允许关联的内部证据
{evidence}

## 本单元已有 issue（如果问题仍存在，返回 existing_issue_id）
{existing_issues}

检查无证据 claim、内部矛盾、逻辑、偏见、时效性和完整性。不得把内部一致性称为
外部已验证。target_section 必须使用当前单元 ID。若 artifact type 为 transition，
只检查连贯性、重复、逻辑跳跃与 unsupported claim；transition 问题必须设置
requires_new_search=false，且不得建议修改 section body。

输出 JSON：
{{
  "overall_assessment": {{
    "quality_score": 1-10,
    "verdict": "pass/needs_revision/major_issues",
    "summary": "本单元评估"
  }},
  "issues": [{{
    "existing_issue_id": "匹配已有 issue 时填写，否则留空",
    "target_section": "{unit_id}",
    "issue_type": "missing_source/logic_error/bias/hallucination/outdated/incomplete",
    "severity": "critical/major/minor",
    "location": "稳定、具体的位置",
    "description": "问题说明",
    "evidence": "内部 evidence 一致性依据",
    "suggestion": "局部修改建议",
    "requires_new_search": true,
    "search_query": "确需新信息时给出针对性 query"
  }}],
  "internal_evidence_checks": [{{
    "evidence_id": "已知 evidence ID",
    "status": "internally_consistent/unmatched/suspicious/contradicted",
    "reason": "仅限内部一致性判断"
  }}],
  "strength_points": ["优点"]
}}"""

    GLOBAL_REVIEW_PROMPT = """你是最终 artifact 的全局一致性审核员。

## 研究问题
{query}

## 所有审核单元及完整分块审核摘要
{unit_reviews}

## 章节顺序与 provenance 覆盖
{artifact_map}

## Writer V2 全局叙事计划
{report_plan}

## 已批准 Figure Manifest
{figure_manifest}

## 最终可发布 Artifact（包含 transition）
{publishable_artifact}

所有单元已逐块检查。现在检查：
1. report_plan 的关键论证、研究问题与 hypothesis outcome 是否落到正文；
2. SUPPORTED/REFUTED/CONTESTED/UNVERIFIED 是否使用了不同且审慎的语言，
   尤其不得把 CONTESTED 写成确定事实；内部 score 不是概率；
3. figure 是否出现在批准章节、是否被正文解释、是否与 evidence lineage 一致；
4. 跨章节重复、全局逻辑、narrative arc、transition 连贯性；
5. 摘要和结论是否确实由最终正文支撑。
若问题仅存在于 transition，target_section 必须填写对应的
transition:<from->to>，不得要求修改 section body。纯编辑、flow、重复和 chart
placement 问题必须 requires_new_search=false。
不要重复创建已经在单元审核中报告的问题，不要宣称做过外部来源验证。

输出 JSON：
{{
  "overall_assessment": {{
    "quality_score": 1-10,
    "verdict": "pass/needs_revision/major_issues",
    "summary": "全局评估"
  }},
  "issues": [{{
    "existing_issue_id": "",
    "target_section": "global",
    "issue_type": "logic_error/bias/hallucination/incomplete",
    "severity": "critical/major/minor",
    "location": "跨章节位置",
    "description": "问题说明",
    "evidence": "判断依据",
    "suggestion": "修改建议",
    "requires_new_search": false,
    "search_query": ""
  }}],
  "strength_points": ["优点"]
}}"""

    def __init__(
        self, llm_api_key: str, llm_base_url: str, model: str = "qwen-max"
    ):
        super().__init__(
            name="CriticMaster",
            role="毒舌评论家",
            llm_api_key=llm_api_key,
            llm_base_url=llm_base_url,
            model=model,
        )
        self.context_builder = SectionContextBuilder()

    def _ensure_runtime(self, state: ResearchState) -> None:
        if not hasattr(self, "context_builder"):
            self.context_builder = SectionContextBuilder()
        state.setdefault("critic_feedback", [])
        state.setdefault("evidence_gaps", [])
        state.setdefault("pending_search_requests", [])
        state.setdefault("pending_search_queries", [])
        state.setdefault("review_coverage", {})

    async def process(self, state: ResearchState) -> ResearchState:
        if state["phase"] != ResearchPhase.REVIEWING.value:
            return state
        self._ensure_runtime(state)
        if state.get("draft_sections"):
            assemble_report(state)
        self.add_message(
            state,
            "thought",
            {
                "agent": self.name,
                "content": "逐章节审核最终 artifact，并执行全局一致性检查...",
            },
        )
        review_result = await self._review_content(state)
        if not review_result:
            return state

        detected = self._merge_issue_lifecycle(
            state, review_result.get("issues", [])
        )
        assessment = review_result.get("overall_assessment", {})
        state["quality_score"] = assessment.get("quality_score", 0.0)
        active = [
            issue
            for issue in state["critic_feedback"]
            if issue.get("status", "OPEN") != "RESOLVED"
        ]
        state["unresolved_issues"] = len(
            [
                issue
                for issue in active
                if issue.get("severity") in {"critical", "major"}
            ]
        )
        self.add_message(
            state,
            "review",
            {
                "agent": self.name,
                "verdict": assessment.get("verdict"),
                "quality_score": state["quality_score"],
                "issues_count": len(active),
                "critical_issues": sum(
                    issue.get("severity") == "critical" for issue in active
                ),
                "major_issues": sum(
                    issue.get("severity") == "major" for issue in active
                ),
                "summary": assessment.get("summary", ""),
                "reviewed_units": state["review_coverage"].get(
                    "reviewed_units", []
                ),
            },
        )

        verdict = assessment.get("verdict", "needs_revision")
        if verdict == "pass" and not any(
            issue.get("severity") in {"critical", "major"} for issue in active
        ):
            state["phase"] = ResearchPhase.COMPLETED.value
        elif state["iteration"] >= state["max_iterations"]:
            state["phase"] = ResearchPhase.COMPLETED.value
            self.add_message(
                state,
                "warning",
                {
                    "agent": self.name,
                    "content": "已达最大迭代次数，部分问题可能未解决",
                },
            )
        else:
            routing = self._analyze_issues_for_routing(
                {"issues": detected, "missing_aspects": []},
                query=state.get("query", ""),
                outline=state.get("outline", []),
            )
            if routing["should_research"]:
                state["phase"] = ResearchPhase.RE_RESEARCHING.value
                state["pending_search_requests"] = routing["search_requests"]
                state["pending_search_queries"] = routing["search_queries"]
            else:
                state["phase"] = ResearchPhase.REVISING.value
            state["iteration"] += 1
        return state

    @staticmethod
    def _chunks(content: str, size: int) -> List[Tuple[int, int, str]]:
        if not content:
            return [(0, 0, "（暂无内容）")]
        chunks = []
        start = 0
        while start < len(content):
            end = min(start + size, len(content))
            chunks.append((start, end, content[start:end]))
            start = end
        return chunks

    def _artifact_units(
        self, state: ResearchState
    ) -> List[Dict[str, Any]]:
        units: List[Dict[str, Any]] = []
        transition_to_by_from = {
            str(left.get("id")): str(right.get("id"))
            for left, right in adjacent_section_pairs(state)
        }
        components = state.get("report_components", {})
        summary = components.get("executive_summary", {})
        if isinstance(summary, Mapping) and summary.get("content"):
            units.append(
                {
                    "id": "executive_summary",
                    "title": "执行摘要",
                    "content": summary["content"],
                    "evidence_ids": summary.get("evidence_ids", []),
                }
            )
        for section in state.get("outline", []):
            section_id = str(section.get("id", ""))
            content = state.get("draft_sections", {}).get(section_id, "")
            if content:
                units.append(
                    {
                        "id": section_id,
                        "title": section.get("title", section_id),
                        "content": content,
                        "evidence_ids": state.get("section_provenance", {})
                        .get(section_id, {})
                        .get("evidence_ids", []),
                        "section": section,
                    }
                )
                next_section_id = transition_to_by_from.get(section_id)
                if next_section_id:
                    key = transition_key(section_id, next_section_id)
                    transition = current_transition_content(
                        state, section_id, next_section_id
                    )
                    if transition:
                        units.append(
                            {
                                "id": transition_unit_id(key),
                                "title": f"章节过渡 {key}",
                                "content": transition,
                                "evidence_ids": [],
                                "artifact_type": "transition",
                                "transition_key": key,
                            }
                        )
        conclusions = components.get("conclusions", {})
        if isinstance(conclusions, Mapping) and conclusions.get("items"):
            units.append(
                {
                    "id": "conclusions",
                    "title": "核心结论",
                    "content": "\n".join(conclusions["items"]),
                    "evidence_ids": conclusions.get("evidence_ids", []),
                }
            )
        outlook = components.get("outlook", {})
        if isinstance(outlook, Mapping) and outlook.get("content"):
            units.append(
                {
                    "id": "outlook",
                    "title": "未来展望",
                    "content": outlook["content"],
                    "evidence_ids": outlook.get("evidence_ids", []),
                }
            )
        return units

    def _evidence_for_unit(
        self, state: ResearchState, unit: Mapping[str, Any]
    ) -> List[Dict[str, Any]]:
        allowed = {
            str(item_id) for item_id in unit.get("evidence_ids", [])
        }
        resolver = CitationResolver(state)
        section = unit.get("section")
        if section:
            context = self.context_builder.build(
                state, section, record_gap=False
            )
            record_candidates: List[Tuple[Mapping[str, Any], bool]] = [
                *((item, True) for item in context.facts),
                *(
                    (item, False)
                    for item in (
                        *context.data_points,
                        *context.insights,
                        *context.derived_artifacts,
                    )
                ),
            ]
        else:
            record_candidates = [
                (item, field == "facts")
                for field in (
                    "facts",
                    "data_points",
                    "insight_records",
                    "derived_artifacts",
                )
                for item in state.get(field, [])
                if isinstance(item, Mapping)
                and str(item.get("id") or item.get("evidence_id")) in allowed
            ]
        records = [
            item
            for item, is_fact in record_candidates
            if evidence_id(item) in allowed
            and resolver.sources_for_evidence(item, item_is_fact=is_fact)
        ]
        return [
            {
                "id": item.get("id") or item.get("evidence_id"),
                "content": item.get("content")
                or item.get("name")
                or item.get("description")
                or item.get("output"),
                "value": item.get("value"),
                "unit": item.get("unit"),
                "source_name": item.get("source_name") or item.get("source"),
                "credibility": item.get("credibility_score")
                or item.get("confidence"),
                "external_verification": "not_performed",
            }
            for item in records
        ]

    async def _review_content(self, state: ResearchState) -> Dict[str, Any]:
        """Review every final-artifact unit and then global consistency."""
        self._ensure_runtime(state)
        units = self._artifact_units(state)
        all_issues: List[Dict[str, Any]] = []
        unit_results: List[Dict[str, Any]] = []
        coverage: List[Dict[str, Any]] = []
        scores: List[float] = []

        for unit in units:
            chunks = self._chunks(unit["content"], self.REVIEW_CHUNK_CHARS)
            evidence = self._evidence_for_unit(state, unit)
            existing = [
                issue
                for issue in state.get("critic_feedback", [])
                if str(issue.get("target_section")) == unit["id"]
                and issue.get("status", "OPEN") != "RESOLVED"
            ]
            for index, (start, end, content) in enumerate(chunks, 1):
                response = await self.call_llm(
                    system_prompt=(
                        "你执行内部 evidence consistency review，"
                        "不得冒充外部来源验证。"
                    ),
                    user_prompt=self.UNIT_REVIEW_PROMPT.format(
                        query=state.get("query", ""),
                        artifact_type=unit.get("artifact_type", "section"),
                        unit_id=unit["id"],
                        unit_title=unit["title"],
                        chunk_index=index,
                        chunk_count=len(chunks),
                        content=content,
                        evidence=json.dumps(evidence, ensure_ascii=False),
                        existing_issues=json.dumps(
                            existing, ensure_ascii=False
                        ),
                    ),
                    json_mode=True,
                    temperature=0.2,
                    max_tokens=10000,
                )
                result = self.parse_json_response(response) or {}
                assessment = result.get("overall_assessment", {})
                if isinstance(assessment.get("quality_score"), (int, float)):
                    scores.append(float(assessment["quality_score"]))
                chunk_issues = result.get("issues", [])
                for issue in chunk_issues:
                    issue["target_section"] = unit["id"]
                    issue["review_chunk"] = {
                        "index": index,
                        "start": start,
                        "end": end,
                    }
                all_issues.extend(chunk_issues)
                unit_results.append(
                    {
                        "unit_id": unit["id"],
                        "chunk": index,
                        "assessment": assessment,
                        "issues": chunk_issues,
                    }
                )
                coverage.append(
                    {
                        "unit_id": unit["id"],
                        "chunk": index,
                        "start": start,
                        "end": end,
                    }
                )

        artifact_map = [
            {
                "id": unit["id"],
                "title": unit["title"],
                "content_length": len(unit["content"]),
                "evidence_ids": unit.get("evidence_ids", []),
            }
            for unit in units
        ]
        plan_sections = {
            str(item.get("section_id")): item
            for item in state.get("report_plan", {}).get("sections", [])
            if isinstance(item, Mapping)
        }
        for item in artifact_map:
            planned = plan_sections.get(str(item["id"]), {})
            item["purpose"] = planned.get("purpose", "")
            item["planned_claim_ids"] = [
                claim.get("claim_id")
                for claim in planned.get("planned_claims", [])
                if isinstance(claim, Mapping)
            ]
            item["planned_figure_ids"] = planned.get("figure_ids", [])
        global_response = await self.call_llm(
            system_prompt="你检查最终 artifact 的跨章节一致性。",
            user_prompt=self.GLOBAL_REVIEW_PROMPT.format(
                query=state.get("query", ""),
                unit_reviews=json.dumps(unit_results, ensure_ascii=False),
                artifact_map=json.dumps(artifact_map, ensure_ascii=False),
                report_plan=json.dumps(
                    state.get("report_plan", {}), ensure_ascii=False
                ),
                figure_manifest=json.dumps(
                    state.get("figure_manifest", []), ensure_ascii=False
                ),
                publishable_artifact=state.get("final_report", ""),
            ),
            json_mode=True,
            temperature=0.2,
            max_tokens=10000,
        )
        global_result = self.parse_json_response(global_response) or {}
        global_assessment = global_result.get("overall_assessment", {})
        if isinstance(global_assessment.get("quality_score"), (int, float)):
            scores.append(float(global_assessment["quality_score"]))
        all_issues.extend(global_result.get("issues", []))

        self._inject_evidence_gap_issues(state, all_issues)
        self._inject_writer_v2_artifact_issues(state, all_issues)
        severe = any(
            issue.get("severity") in {"critical", "major"}
            for issue in all_issues
        )
        overall = {
            "quality_score": min(scores) if scores else 0.0,
            "verdict": (
                "major_issues"
                if any(issue.get("severity") == "critical" for issue in all_issues)
                else "needs_revision"
                if severe
                else global_assessment.get("verdict", "pass")
            ),
            "summary": global_assessment.get(
                "summary", "Completed section and global artifact review"
            ),
        }
        state["review_coverage"] = {
            "artifact_sha256": artifact_digest(state.get("final_report", "")),
            "reviewed_units": [unit["id"] for unit in units],
            "chunks": coverage,
            "global_review": True,
            "complete": all(
                sum(
                    chunk["end"] - chunk["start"]
                    for chunk in coverage
                    if chunk["unit_id"] == unit["id"]
                )
                >= len(unit["content"])
                for unit in units
            ),
        }
        return {
            "overall_assessment": overall,
            "issues": all_issues,
            "unit_reviews": unit_results,
            "global_review": global_result,
            "internal_evidence_checks_only": True,
            "external_source_verification_performed": False,
        }

    @staticmethod
    def _inject_evidence_gap_issues(
        state: ResearchState, issues: List[Dict[str, Any]]
    ) -> None:
        existing_targets = {
            str(issue.get("target_section"))
            for issue in issues
            if issue.get("requires_new_search")
        }
        for gap in state.get("evidence_gaps", []):
            if gap.get("status", "OPEN") == "RESOLVED":
                continue
            section_id = str(gap.get("section_id", ""))
            if section_id in existing_targets:
                continue
            issues.append(
                {
                    "target_section": section_id,
                    "issue_type": "incomplete",
                    "severity": "major",
                    "location": "section evidence context",
                    "description": gap.get("missing", "Missing section evidence"),
                    "evidence": f"evidence_gap_id={gap.get('id')}",
                    "suggestion": "Run targeted research before factual drafting",
                    "requires_new_search": True,
                    "search_query": "targeted evidence for "
                    + str(gap.get("section_title", section_id)),
                    "evidence_gap_id": gap.get("id"),
                }
            )

    @staticmethod
    def _inject_writer_v2_artifact_issues(
        state: ResearchState, issues: List[Dict[str, Any]]
    ) -> None:
        """Add deterministic coverage issues without pretending to fact-check."""
        plan_sections = {
            str(item.get("section_id")): item
            for item in state.get("report_plan", {}).get("sections", [])
            if isinstance(item, Mapping) and item.get("section_id")
        }
        approved_figures = {
            str(item.get("chart_id")): item
            for item in state.get("figure_manifest", [])
            if isinstance(item, Mapping)
            and item.get("eligible_for_report") is True
            and item.get("chart_id")
        }
        existing_keys = {
            (
                str(issue.get("target_section")),
                str(issue.get("location")),
                str(issue.get("description")),
            )
            for issue in issues
        }

        def append(issue: Dict[str, Any]) -> None:
            key = (
                str(issue.get("target_section")),
                str(issue.get("location")),
                str(issue.get("description")),
            )
            if key not in existing_keys:
                issues.append(issue)
                existing_keys.add(key)

        for section_id, planned in plan_sections.items():
            content = str(state.get("draft_sections", {}).get(section_id, ""))
            standalone_chart_ids = set(standalone_chart_markers(content))
            provenance_ids = set(
                state.get("section_provenance", {})
                .get(section_id, {})
                .get("evidence_ids", [])
            )
            for claim in planned.get("planned_claims", []):
                if not isinstance(claim, Mapping):
                    continue
                claim_ids = set(claim.get("evidence_ids", []) or [])
                if claim_ids and not claim_ids.intersection(provenance_ids):
                    append(
                        {
                            "target_section": section_id,
                            "issue_type": "incomplete",
                            "severity": "major",
                            "location": str(
                                claim.get("claim_id", "planned claim")
                            ),
                            "description": (
                                "Narrative plan claim is not represented in "
                                "the section provenance"
                            ),
                            "evidence": "internal report_plan coverage check",
                            "suggestion": (
                                "Revise this section within its existing "
                                "evidence scope"
                            ),
                            "requires_new_search": False,
                            "search_query": "",
                        }
                    )

            planned_chart_ids = [
                str(chart_id)
                for chart_id in planned.get("figure_ids", [])
                if chart_id
                and str(chart_id) in approved_figures
                and str(
                    approved_figures[str(chart_id)].get("section_id", "")
                )
                == section_id
            ]
            assigned_chart_ids = [
                chart_id
                for chart_id, figure in approved_figures.items()
                if str(figure.get("section_id")) == section_id
            ]
            for chart_id in dict.fromkeys(
                planned_chart_ids + assigned_chart_ids
            ):
                # Figure placement follows the shared standalone chart marker
                # contract: only recognized standalone markers count, so a
                # marker buried in a code fence or inline prose is still
                # reported as a missing figure.
                if chart_id not in standalone_chart_ids:
                    append(
                        {
                            "target_section": section_id,
                            "issue_type": "incomplete",
                            "severity": "major",
                            "location": f"figure:{chart_id}",
                            "description": (
                                "Planned approved figure is missing from its "
                                "assigned section"
                            ),
                            "evidence": "internal figure manifest check",
                            "suggestion": (
                                "Integrate and explain the approved figure "
                                "without adding new facts"
                            ),
                            "requires_new_search": False,
                            "search_query": "",
                        }
                    )
                    continue
                marker = f"[[chart:{chart_id}]]"
                before, after = content.split(marker, 1)
                context = (before[-240:] + after[:240]).strip()
                context = re.sub(r"[^\w\u4e00-\u9fff]+", "", context)
                if len(context) < 30:
                    append(
                        {
                            "target_section": section_id,
                            "issue_type": "incomplete",
                            "severity": "major",
                            "location": f"figure:{chart_id}",
                            "description": (
                                "Figure is present but lacks nearby analytical "
                                "explanation"
                            ),
                            "evidence": "internal figure context check",
                            "suggestion": (
                                "Explain what the figure contributes using "
                                "only section-allowed evidence"
                            ),
                            "requires_new_search": False,
                            "search_query": "",
                        }
                    )

    def _merge_issue_lifecycle(
        self, state: ResearchState, detected_issues: Iterable[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        current_by_id = {
            issue.get("id"): issue for issue in state["critic_feedback"]
        }
        current_by_fp = {
            issue.get("fingerprint") or issue_fingerprint(issue): issue
            for issue in state["critic_feedback"]
        }
        seen_ids = set()
        merged_detected = []
        for raw in detected_issues:
            issue = dict(raw)
            existing = None
            existing_id = issue.pop("existing_issue_id", "")
            if existing_id:
                existing = current_by_id.get(existing_id)
            fingerprint = issue_fingerprint(issue)
            if existing is None:
                existing = current_by_fp.get(fingerprint)
            if existing is None:
                issue_id = f"issue_{fingerprint[:12]}"
                issue.update(
                    {
                        "id": issue_id,
                        "fingerprint": fingerprint,
                        "status": "OPEN",
                        "resolved": False,
                        "created_iteration": state.get("iteration", 0),
                        "history": [
                            {
                                "from": None,
                                "to": "OPEN",
                                "actor": "CriticMaster",
                                "note": "Issue created",
                            }
                        ],
                    }
                )
                state["critic_feedback"].append(issue)
                current_by_id[issue_id] = issue
                current_by_fp[fingerprint] = issue
                existing = issue
            else:
                previous_status = existing.get("status", "OPEN")
                for key, value in issue.items():
                    if key not in {"id", "history", "status", "resolved"}:
                        existing[key] = value
                existing["fingerprint"] = existing.get("fingerprint") or fingerprint
                if previous_status in {"ADDRESSED", "VERIFIED", "RESOLVED"}:
                    transition_issue(
                        existing,
                        "OPEN",
                        "CriticMaster",
                        "Issue is still present after review",
                    )
            seen_ids.add(existing["id"])
            merged_detected.append(existing)

        reviewed_units = set(
            state.get("review_coverage", {}).get("reviewed_units", [])
        )
        for issue in state["critic_feedback"]:
            target = str(issue.get("target_section", "global"))
            target_reviewed = target in reviewed_units or target in {"global", "全局"}
            if (
                issue.get("status") == "ADDRESSED"
                and issue.get("id") not in seen_ids
                and target_reviewed
            ):
                transition_issue(
                    issue, "VERIFIED", "CriticMaster", "Issue absent in re-review"
                )
                transition_issue(
                    issue, "RESOLVED", "CriticMaster", "Verification completed"
                )
        return merged_detected

    def _analyze_issues_for_routing(
        self,
        review_result: Dict[str, Any],
        *,
        query: str = "",
        outline: Iterable[Mapping[str, Any]] = (),
    ) -> Dict[str, Any]:
        """Prioritize every explicit evidence request; no ratio heuristic."""
        titles = {
            str(section.get("id")): str(section.get("title", ""))
            for section in outline
        }
        severity_rank = {"critical": 0, "major": 1, "minor": 2}
        candidates = []
        for order, issue in enumerate(review_result.get("issues", [])):
            if not issue.get("requires_new_search"):
                continue
            target = str(issue.get("target_section") or "global")
            planned_query = str(issue.get("search_query") or "").strip()
            if not planned_query:
                planned_query = " ".join(
                    part
                    for part in (
                        query,
                        titles.get(target, target),
                        str(issue.get("description", "")),
                    )
                    if part
                )
            candidates.append(
                (
                    severity_rank.get(issue.get("severity", "minor"), 2),
                    order,
                    {
                        "issue_id": issue.get("id"),
                        "trigger_issue_ids": [issue.get("id")],
                        "target_section": target,
                        "severity": issue.get("severity", "minor"),
                        "query": planned_query,
                    },
                )
            )
        candidates.sort(key=lambda value: (value[0], value[1]))
        dedup: Dict[str, Dict[str, Any]] = {}
        for _, _, request in candidates:
            key = normalize_issue_text(request["query"])
            if not key:
                continue
            if key in dedup:
                issue_id = request["issue_id"]
                if issue_id not in dedup[key]["trigger_issue_ids"]:
                    dedup[key]["trigger_issue_ids"].append(issue_id)
                continue
            dedup[key] = request
            if len(dedup) == 5:
                break
        requests = list(dedup.values())
        return {
            "should_research": bool(requests),
            "search_queries": [request["query"] for request in requests],
            "search_requests": requests,
        }
