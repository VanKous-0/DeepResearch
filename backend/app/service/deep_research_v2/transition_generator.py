"""The only LLM-facing entry point for constrained report transitions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, MutableMapping

from .transition_layer import (
    adjacent_section_pairs,
    build_transition_context,
    prune_non_adjacent_transitions,
    section_digest,
    transition_key,
    transition_record_is_current,
    validate_transition_content,
)


TRANSITION_PROMPT = """你只负责为两个相邻章节生成简短过渡文本。

## 相邻章节的受限上下文
{adjacent_context}

## 权限边界
1. 仅做承上启下、主题转换和逻辑递进。
2. 只写一至三句话，不得输出标题、列表或完整报告。
3. 不得修改或复述章节正文，不得新增研究结论。
4. 不得新增、近似改写或重新计算任何数字。
5. 不得输出 URL、citation、source、evidence ID 或 references。
6. 不得引入上下文没有支持的新事实。

只输出 JSON：
{{
  "transition": "简短自然的过渡文本"
}}"""


async def refresh_transitions(
    llm_owner: Any,
    state: MutableMapping[str, Any],
    *,
    force_keys: set[str] | None = None,
    only_keys: set[str] | None = None,
) -> set[str]:
    """Generate stale transitions, optionally only explicit fallback keys."""
    force = force_keys or set()
    transitions = state.setdefault("report_transitions", {})
    prune_non_adjacent_transitions(state)
    generated: set[str] = set()
    drafts = state.get("draft_sections", {})

    for from_section, to_section in adjacent_section_pairs(state):
        from_id = str(from_section.get("id", ""))
        to_id = str(to_section.get("id", ""))
        key = transition_key(from_id, to_id)
        if only_keys is not None and key not in only_keys:
            continue
        from_content = str(drafts.get(from_id, ""))
        to_content = str(drafts.get(to_id, ""))
        existing = transitions.get(key)
        if key not in force and transition_record_is_current(
            existing, from_id, to_id, from_content, to_content
        ):
            continue

        # A stale transition must never survive a failed refresh.
        transitions.pop(key, None)
        context = build_transition_context(state, from_section, to_section)
        try:
            response = await llm_owner.call_llm(
                system_prompt=(
                    "你只拥有相邻章节 transition 的写权限，"
                    "没有 section、evidence、citation 或 report 写权限。"
                ),
                user_prompt=TRANSITION_PROMPT.format(
                    adjacent_context=json.dumps(context, ensure_ascii=False)
                ),
                json_mode=True,
                temperature=0.2,
                max_tokens=600,
            )
            result = llm_owner.parse_json_response(response) or {}
            content = validate_transition_content(result.get("transition"))
            if not content:
                continue
            transitions[key] = {
                "from_section": from_id,
                "to_section": to_id,
                "content": content,
                "from_digest": section_digest(from_content),
                "to_digest": section_digest(to_content),
                "generated_at": datetime.now(timezone.utc).isoformat(),
            }
            generated.add(key)
        except Exception as exc:
            logger = getattr(llm_owner, "logger", None)
            if logger:
                logger.warning("Transition generation failed for %s: %s", key, exc)
    return generated
