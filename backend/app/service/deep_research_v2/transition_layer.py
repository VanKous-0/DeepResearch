"""Constrained, non-evidentiary transition artifacts between report sections."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, MutableMapping, Tuple

from .content_safety import sanitize_model_markdown


MAX_TRANSITION_CHARS = 500
PREVIOUS_SECTION_TAIL_CHARS = 800
NEXT_SECTION_HEAD_CHARS = 400

_URL_PATTERN = re.compile(r"(?:https?://|www\.)", re.IGNORECASE)
_DIGIT_PATTERN = re.compile(r"\d")
_CITATION_PATTERN = re.compile(
    r"(?:\[\[?evidence:|\[[^\]]+\]\([^)]+\)|参考文献|来源\s*[:：]|source\s*:)",
    re.IGNORECASE,
)
_STRUCTURAL_PATTERN = re.compile(r"(?m)^\s*(?:#{1,6}\s|[-*+]\s|\|)")
_CUSTOM_MARKER_PATTERN = re.compile(r"\[\[[^\]\n]*(?:\]\]|$)")
_SENTENCE_END_PATTERN = re.compile(r"[。！？!?]+")


def section_digest(content: str) -> str:
    """Digest the exact stored section bytes represented by the Python string."""
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def transition_key(from_section_id: str, to_section_id: str) -> str:
    """Stable, human-readable adjacency identity."""
    return f"{from_section_id}->{to_section_id}"


def transition_unit_id(key: str) -> str:
    return f"transition:{key}"


def adjacent_section_pairs(
    state: Mapping[str, Any],
) -> List[Tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """Return adjacent publishable sections in deterministic outline order."""
    draft_sections = state.get("draft_sections", {})
    published = [
        section
        for section in state.get("outline", [])
        if draft_sections.get(str(section.get("id", "")))
    ]
    return list(zip(published, published[1:]))


def build_transition_context(
    state: Mapping[str, Any],
    from_section: Mapping[str, Any],
    to_section: Mapping[str, Any],
) -> Dict[str, Any]:
    """Build the only context the transition model is allowed to see."""
    drafts = state.get("draft_sections", {})
    from_id = str(from_section.get("id", ""))
    to_id = str(to_section.get("id", ""))
    from_content = str(drafts.get(from_id, ""))
    to_content = str(drafts.get(to_id, ""))
    return {
        "from_section": {
            "id": from_id,
            "title": from_section.get("title", ""),
            "description": from_section.get("description", ""),
            "key_points": from_section.get("key_points", []),
            "tail": from_content[-PREVIOUS_SECTION_TAIL_CHARS:],
        },
        "to_section": {
            "id": to_id,
            "title": to_section.get("title", ""),
            "description": to_section.get("description", ""),
            "key_points": to_section.get("key_points", []),
            "head": to_content[:NEXT_SECTION_HEAD_CHARS],
        },
    }


def validate_transition_content(content: Any) -> str | None:
    """Reject obvious factual, citation, URL and structural authority."""
    if not isinstance(content, str):
        return None
    value = content.strip()
    if not value or len(value) > MAX_TRANSITION_CHARS:
        return None
    safety = sanitize_model_markdown(value)
    if (
        not safety["valid"]
        or safety["content"] != value
        or _URL_PATTERN.search(value)
        or _DIGIT_PATTERN.search(value)
        or _CITATION_PATTERN.search(value)
        or _CUSTOM_MARKER_PATTERN.search(value)
        or _STRUCTURAL_PATTERN.search(value)
    ):
        return None
    sentence_count = len(_SENTENCE_END_PATTERN.findall(value))
    if sentence_count > 3:
        return None
    return value


def transition_record_is_current(
    record: Mapping[str, Any] | None,
    from_section_id: str,
    to_section_id: str,
    from_content: str,
    to_content: str,
) -> bool:
    if not isinstance(record, Mapping):
        return False
    return (
        record.get("from_section") == from_section_id
        and record.get("to_section") == to_section_id
        and record.get("from_digest") == section_digest(from_content)
        and record.get("to_digest") == section_digest(to_content)
        and validate_transition_content(record.get("content")) is not None
    )


def current_transition_content(
    state: Mapping[str, Any],
    from_section_id: str,
    to_section_id: str,
) -> str:
    """Return only a safe transition bound to current adjacent section bytes."""
    drafts = state.get("draft_sections", {})
    key = transition_key(from_section_id, to_section_id)
    record = state.get("report_transitions", {}).get(key)
    from_content = str(drafts.get(from_section_id, ""))
    to_content = str(drafts.get(to_section_id, ""))
    if not transition_record_is_current(
        record,
        from_section_id,
        to_section_id,
        from_content,
        to_content,
    ):
        return ""
    return validate_transition_content(record.get("content")) or ""


def prune_non_adjacent_transitions(state: MutableMapping[str, Any]) -> None:
    """Remove cache entries that no longer correspond to the current outline."""
    valid_keys = {
        transition_key(str(left.get("id")), str(right.get("id")))
        for left, right in adjacent_section_pairs(state)
    }
    transitions = state.setdefault("report_transitions", {})
    for key in list(transitions):
        if key not in valid_keys:
            transitions.pop(key, None)
