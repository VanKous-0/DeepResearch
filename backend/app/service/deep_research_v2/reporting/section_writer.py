"""Evidence-scoped initial and targeted section writing."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Mapping

from ..quality_pipeline import CitationResolver
from .models import mapping_list
from .validators import (
    factual_numeric_tokens,
    reportable_numeric_tokens,
    validate_section_markers,
)


class NumericAuthorityViolation(ValueError):
    """A model-authored section introduced numbers outside evidence scope."""

    def __init__(self, tokens: set[str]):
        self.tokens = tuple(sorted(tokens))
        super().__init__("unsupported numeric tokens: " + ", ".join(self.tokens))


class EvidenceScopedSectionWriter:
    """The only LLM stage with section-body write authority."""

    INITIAL_PROMPT = """你正在撰写专业研究报告的一个分析章节。

## 章节为什么存在
{section}

## 它在全文叙事中的位置
{narrative}

## 需要综合判断的 Hypothesis
{hypotheses}

## Planned claims 与本章可用证据
{evidence}

## 已批准并应参与论证的图表
{figures}

## 相邻章节的紧凑上下文
{adjacent_context}

## 行文目标
- claim-first：先给出有依据的判断，再综合解释多条证据及 implication。
- 对 SUPPORTED、REFUTED、CONTESTED、UNVERIFIED 使用不同的审慎措辞。
- 避免背景复读、证据清单式复述、SEO/新闻摘要腔和空洞套话。
- 图表必须在上下文中得到解释，不得作为装饰裸放。
- 建议篇幅约 {target_length} 字，可按证据密度自然调整。

## 最后的权限边界
1. 事实性判断只能使用 allowed_evidence_ids，并写作
   [[evidence:真实ID]]；Hypothesis ID 永远不是 evidence。
2. 图表只能使用 allowed_chart_ids，并写作 [[chart:真实ID]]。
3. 不得创建数字、URL、source metadata、evidence ID 或 chart ID。
4. 证据不足时明确保留不确定性，不得用常识补齐。
5. 不要重复章节标题。

只输出 JSON：
{{
  "content": "本章节完整 Markdown 正文",
  "key_points": ["章节要点"],
  "section_summary": "供相邻章节使用的短摘要"
}}"""

    REWRITE_PROMPT = """你只拥有一个指定章节的局部修订权限。

## 目标章节
{section}

## 当前章节正文
{original_content}

## 本轮结构化 editorial actions / Critic issues
{editorial_actions}

## 原章节叙事目的、Hypothesis 与相邻摘要
{narrative_context}

## 本章节原有且仍然唯一合法的 evidence / figure scope
{scoped_packet}

## 行文目标
- 处理命中的问题，同时保留没有问题的分析和自然叙事。
- 修订后返回这一章的完整正文；不得改写或输出其他章节。
- 图表必须放在有解释的论证上下文中。

## 最后的权限边界
1. 只能使用 allowed_evidence_ids 的 [[evidence:真实ID]]。
2. 只能使用 allowed_chart_ids 的 [[chart:真实ID]]。
3. 不得创建数字、URL、来源或 ID，不得跨章节取证。
4. addressed_issue_ids 只表示尝试处理，最终 RESOLVED 仍由 Critic 验证。

只输出 JSON：
{{
  "revised_content": "修订后的完整章节 Markdown",
  "key_points": ["修订后要点"],
  "section_summary": "修订后短摘要",
  "addressed_issue_ids": ["本轮尝试处理的 Critic issue ID"],
  "changes_made": ["修改说明"],
  "unable_to_address": ["无法处理的问题及原因"]
}}"""

    def __init__(self, llm_owner: Any):
        self.llm_owner = llm_owner

    @staticmethod
    def _target_length(packet: Mapping[str, Any]) -> int:
        narrative = packet.get("narrative", {})
        narrative = narrative if isinstance(narrative, Mapping) else {}
        claims = len(mapping_list(narrative.get("planned_claims", [])))
        evidence = packet.get("evidence", {})
        evidence_count = (
            sum(len(mapping_list(items)) for items in evidence.values())
            if isinstance(evidence, Mapping)
            else 0
        )
        return min(1800, max(450, 420 + claims * 180 + evidence_count * 45))

    @staticmethod
    def _json(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)

    @staticmethod
    def _numeric_authority(packet: Mapping[str, Any]) -> set[str]:
        evidence = packet.get("evidence", {})
        if not isinstance(evidence, Mapping):
            return set()
        result: set[str] = set()
        for records in evidence.values():
            for record in mapping_list(records):
                result.update(reportable_numeric_tokens(record))
        return result

    _EVIDENCE_SPLIT = re.compile(r"\[\[evidence:([^\]]+)\]\]")

    @staticmethod
    def _lineage_numeric_authority(
        resolver: CitationResolver, item_id: str
    ) -> set[str]:
        """Numbers authorized by one cited evidence item and its lineage."""
        tokens: set[str] = set()
        visiting: set[str] = set()

        def walk(current_id: str) -> None:
            if not current_id or current_id in visiting:
                return
            visiting.add(current_id)
            item = resolver.evidence_by_id(current_id)
            if item is not None:
                tokens.update(reportable_numeric_tokens(item))
                for parent_id in item.get("input_evidence_ids", []) or []:
                    walk(str(parent_id))

        walk(item_id)
        return tokens

    def _marker_local_unsupported(
        self,
        state: Mapping[str, Any],
        content: str,
        section_authority: set[str],
    ) -> set[str]:
        """Numeric tokens whose claim-local citation attribution is invalid.

        The prose between a marker and the previous marker is attributed to
        that marker: its numbers must be authorized by the cited evidence
        item and its lineage. Numbers from evidence A presented under a
        marker for evidence B are rejected even when both belong to the
        section union. Trailing prose without any marker falls back to
        section-level authority.
        """
        resolver = CitationResolver(state)
        authority_cache: Dict[str, set[str]] = {}
        unsupported: set[str] = set()
        spans: list[tuple[str, str]] = []
        last_end = 0
        for match in self._EVIDENCE_SPLIT.finditer(content):
            spans.append(
                (content[last_end : match.start()], match.group(1).strip())
            )
            last_end = match.end()
        spans.append((content[last_end:], ""))

        for span, item_id in spans:
            tokens = factual_numeric_tokens(span)
            if not tokens:
                continue
            if item_id:
                if item_id not in authority_cache:
                    authority_cache[item_id] = (
                        self._lineage_numeric_authority(resolver, item_id)
                    )
                allowed = authority_cache[item_id]
            else:
                allowed = section_authority
            unsupported.update(tokens - allowed)
        return unsupported

    async def write(
        self,
        state: Mapping[str, Any],
        packet: Mapping[str, Any],
        *,
        rewrite: bool = False,
    ) -> Dict[str, Any] | None:
        if rewrite:
            prompt = self.REWRITE_PROMPT.format(
                section=self._json(packet.get("section", {})),
                original_content=str(packet.get("original_content", "")),
                editorial_actions=self._json(
                    packet.get("editorial_actions", [])
                ),
                narrative_context=self._json(
                    {
                        "narrative": packet.get("narrative", {}),
                        "hypotheses": packet.get("hypotheses", []),
                        "adjacent_context": packet.get("adjacent_context", {}),
                    }
                ),
                scoped_packet=self._json(
                    {
                        "evidence": packet.get("evidence", {}),
                        "figures": packet.get("figures", []),
                        "allowed_evidence_ids": packet.get(
                            "allowed_evidence_ids", []
                        ),
                        "allowed_chart_ids": packet.get(
                            "allowed_chart_ids", []
                        ),
                        "evidence_gaps": packet.get("evidence_gaps", []),
                    }
                ),
            )
            system = (
                "你是 targeted section rewriter；只能修改指定章节，"
                "且必须保持原 evidence/figure allowlist。"
            )
        else:
            prompt = self.INITIAL_PROMPT.format(
                section=self._json(packet.get("section", {})),
                narrative=self._json(packet.get("narrative", {})),
                hypotheses=self._json(packet.get("hypotheses", [])),
                evidence=self._json(
                    {
                        "planned_claims": (
                            packet.get("narrative", {}).get(
                                "planned_claims", []
                            )
                            if isinstance(packet.get("narrative"), Mapping)
                            else []
                        ),
                        "records": packet.get("evidence", {}),
                        "allowed_evidence_ids": packet.get(
                            "allowed_evidence_ids", []
                        ),
                    }
                ),
                figures=self._json(
                    {
                        "figures": packet.get("figures", []),
                        "allowed_chart_ids": packet.get(
                            "allowed_chart_ids", []
                        ),
                    }
                ),
                adjacent_context=self._json(
                    packet.get("adjacent_context", {})
                ),
                target_length=self._target_length(packet),
            )
            system = (
                "你撰写一章有主线的研究分析；先完成分析目的，"
                "最后严格遵守 evidence/figure 权限。"
            )

        response = await self.llm_owner.call_llm(
            system_prompt=system,
            user_prompt=prompt,
            json_mode=True,
            temperature=0.25 if rewrite else 0.3,
            max_tokens=16000,
        )
        result = self.llm_owner.parse_json_response(response) or {}
        content_key = "revised_content" if rewrite else "content"
        raw_content = result.get(content_key)
        if not isinstance(raw_content, str) or not raw_content.strip():
            return None

        validation = validate_section_markers(
            raw_content,
            allowed_evidence_ids=packet.get("allowed_evidence_ids", []),
            allowed_chart_ids=packet.get("allowed_chart_ids", []),
        )
        section_authority = self._numeric_authority(packet)
        unsupported_numbers: set[str] = set()
        # key_points and section_summary are section metadata, not cited
        # prose: keep them on section-level authority.
        for value in [
            *[
                item
                for item in result.get("key_points", [])
                if isinstance(item, str)
            ],
            *(
                [result["section_summary"]]
                if isinstance(result.get("section_summary"), str)
                else []
            ),
        ]:
            unsupported_numbers.update(
                factual_numeric_tokens(value) - section_authority
            )
        # The section body itself is claim/marker-local: numbers next to a
        # marker must be authorized by that marker's evidence lineage.
        unsupported_numbers.update(
            self._marker_local_unsupported(
                state, validation["content"], section_authority
            )
        )
        if unsupported_numbers:
            raise NumericAuthorityViolation(unsupported_numbers)

        resolver = CitationResolver(state)
        # Keep opaque markers in durable drafts. Citation URLs are bound only
        # by the deterministic composer, so a later targeted rewrite receives
        # the same evidence IDs instead of mistaking canonical links for
        # model-created URLs.
        content = validation["content"]
        source_ids = list(
            dict.fromkeys(
                source["id"]
                for item_id in validation["used_evidence_ids"]
                if (item := resolver.evidence_by_id(item_id))
                for source in resolver.sources_for_evidence(item)
            )
        )
        return {
            "content": content,
            "used_evidence_ids": validation["used_evidence_ids"],
            "used_chart_ids": validation["used_chart_ids"],
            "invalid_evidence_ids": validation["invalid_evidence_ids"],
            "invalid_chart_ids": validation["invalid_chart_ids"],
            "removed_urls": validation["raw_urls"],
            "source_ids": source_ids,
            "key_points": [
                str(item)
                for item in result.get("key_points", [])
                if isinstance(item, str) and item.strip()
            ][:12],
            "section_summary": str(result.get("section_summary", "")).strip(),
            "addressed_issue_ids": [
                str(item)
                for item in result.get("addressed_issue_ids", [])
                if str(item).strip()
            ],
            "changes_made": [
                str(item)
                for item in result.get("changes_made", [])
                if isinstance(item, str)
            ],
            "unable_to_address": [
                str(item)
                for item in result.get("unable_to_address", [])
                if isinstance(item, str)
            ],
        }
