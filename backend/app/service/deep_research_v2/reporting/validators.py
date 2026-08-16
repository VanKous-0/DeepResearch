"""Deterministic permission checks for Writer V2 model outputs."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping

from ..content_safety import RAW_URL, sanitize_model_markdown
from ..quality_pipeline import (
    replace_standalone_chart_markers,
    standalone_chart_markers,
)
from .models import EditorialAction, mapping_list, safe_text, stable_id, unique_strings


EVIDENCE_MARKER = re.compile(
    r"\[\[evidence:([^\]]+)\]\]|\[evidence:([^\]]+)\]"
)
# Redaction-only pattern: strips any chart-like token from prose so marker
# IDs never contribute numeric tokens. Recognition uses the shared
# standalone chart marker contract in quality_pipeline instead.
CHART_MARKER = re.compile(r"\[\[chart:([^\]]+)\]\]")
_SAFE_MARKER_ID = re.compile(r"^[A-Za-z0-9_.:-]+$")
_NUMERIC_TOKEN = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+|\.\d+)"
    r"(?:\.\d+)?(?:[eE][-+]?\d+)?(?:%|％)?"
)
_REPORTABLE_NUMERIC_FIELDS = ("content", "value", "year", "data", "output")
_NON_REPORTABLE_NUMERIC_KEYS = {
    "id",
    "ids",
    "metadata",
    "meta",
    "credibility",
    "confidence",
    "score",
    "scores",
}


EDITORIAL_ACTION_TYPES = {
    "remove_redundancy",
    "strengthen_bridge",
    "explain_figure",
    "place_figure",
    "align_purpose",
    "strengthen_claim",
    "resolve_contradiction",
    "clarify_uncertainty",
    "remove_unsupported_claim",
}
EDITORIAL_PRIORITIES = {"critical", "major", "minor"}


def _normalize_numeric_token(value: str) -> str:
    token = value.replace(",", "").removesuffix("%").removesuffix("％")
    try:
        number = Decimal(token)
    except InvalidOperation:
        return token.lower()
    if not number.is_finite():
        return token.lower()
    if number == 0:
        return "0"
    sign, digits, exponent = number.as_tuple()
    digits = list(digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
        exponent += 1
    coefficient = "".join(str(digit) for digit in digits)
    return f"{'-' if sign else ''}{coefficient}e{exponent}"


def factual_numeric_tokens(value: Any) -> set[str]:
    """Return normalized prose numbers while ignoring opaque marker IDs."""

    if value is None or isinstance(value, bool):
        return set()
    if isinstance(value, Mapping):
        result: set[str] = set()
        for nested in value.values():
            result.update(factual_numeric_tokens(nested))
        return result
    if isinstance(value, (list, tuple)):
        result = set()
        for nested in value:
            result.update(factual_numeric_tokens(nested))
        return result
    text = unicodedata.normalize("NFKC", str(value))
    text = EVIDENCE_MARKER.sub("", text)
    text = CHART_MARKER.sub("", text)
    return {
        _normalize_numeric_token(match.group(0))
        for match in _NUMERIC_TOKEN.finditer(text)
    }


def reportable_numeric_tokens(record: Mapping[str, Any]) -> set[str]:
    """Numbers authorized by a reportable evidence payload only.

    IDs, source metadata, confidence/credibility values, hypothesis scores, and
    other operational fields intentionally never enter this projection.
    """

    def collect(value: Any) -> set[str]:
        if isinstance(value, Mapping):
            nested_result: set[str] = set()
            for key, nested in value.items():
                normalized_key = str(key).strip().lower()
                if (
                    normalized_key in _NON_REPORTABLE_NUMERIC_KEYS
                    or normalized_key.endswith("_id")
                    or normalized_key.endswith("_ids")
                    or normalized_key.endswith("_score")
                    or normalized_key.endswith("_scores")
                    or "credibility" in normalized_key
                    or "confidence" in normalized_key
                    or "metadata" in normalized_key
                ):
                    continue
                nested_result.update(collect(nested))
            return nested_result
        if isinstance(value, (list, tuple)):
            nested_result = set()
            for nested in value:
                nested_result.update(collect(nested))
            return nested_result
        return factual_numeric_tokens(value)

    result: set[str] = set()
    for field in _REPORTABLE_NUMERIC_FIELDS:
        if field in record:
            result.update(collect(record.get(field)))
    return result


def extract_evidence_markers(content: str) -> List[str]:
    return list(
        dict.fromkeys(
            (match.group(1) or match.group(2) or "").strip()
            for match in EVIDENCE_MARKER.finditer(content or "")
            if (match.group(1) or match.group(2) or "").strip()
        )
    )


def extract_chart_markers(content: str) -> List[str]:
    """Recognized standalone chart marker IDs in document order.

    Delegates to the shared chart marker contract: only standalone
    ``[[chart:id]]`` lines outside fenced code blocks are recognized.
    """
    return standalone_chart_markers(content)


def validate_section_markers(
    content: Any,
    *,
    allowed_evidence_ids: Iterable[str],
    allowed_chart_ids: Iterable[str],
    reject_urls: bool = True,
) -> Dict[str, Any]:
    """Sanitize a section while retaining only its current allowlists.

    The returned used-ID lists are derived from actual markers, never from a
    model-supplied side channel. Unknown chart markers become inert text and
    therefore cannot reach a frontend chart resolver.
    """

    if not isinstance(content, str):
        content = ""
    allowed_evidence = set(unique_strings(list(allowed_evidence_ids)))
    allowed_charts = set(unique_strings(list(allowed_chart_ids)))
    invalid_evidence: List[str] = []
    invalid_charts: List[str] = []
    used_evidence: List[str] = []
    used_charts: List[str] = []

    def evidence_replace(match: re.Match[str]) -> str:
        item_id = (match.group(1) or match.group(2) or "").strip()
        if (
            not _SAFE_MARKER_ID.fullmatch(item_id)
            or item_id not in allowed_evidence
        ):
            invalid_evidence.append(item_id)
            return "[unresolved evidence]"
        used_evidence.append(item_id)
        return f"[[evidence:{item_id}]]"

    sanitized = EVIDENCE_MARKER.sub(evidence_replace, content)

    def chart_replace(chart_id: str) -> str:
        if chart_id not in allowed_charts or chart_id in used_charts:
            invalid_charts.append(chart_id)
            return "[unavailable chart]"
        used_charts.append(chart_id)
        return f"[[chart:{chart_id}]]"

    sanitized = replace_standalone_chart_markers(sanitized, chart_replace)
    safety = sanitize_model_markdown(sanitized, reject_urls=reject_urls)
    sanitized = safety["content"]
    raw_urls = safety["raw_urls"]

    return {
        "content": sanitized,
        "used_evidence_ids": list(dict.fromkeys(used_evidence)),
        "used_chart_ids": list(dict.fromkeys(used_charts)),
        "invalid_evidence_ids": list(dict.fromkeys(invalid_evidence)),
        "invalid_chart_ids": list(dict.fromkeys(invalid_charts)),
        "raw_urls": raw_urls,
        "unsafe_markup": safety["unsafe_markup"],
        "valid": not invalid_evidence
        and not invalid_charts
        and safety["valid"],
    }


def _actions_payload(value: Any) -> List[Mapping[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return []
    if isinstance(value, Mapping):
        value = value.get("actions", [])
    return mapping_list(value)


def validate_editorial_actions(
    value: Any,
    *,
    allowed_evidence_by_section: Mapping[str, Iterable[str]],
    figure_manifest: Iterable[Mapping[str, Any]] = (),
    claim_ids_by_section: Mapping[str, Iterable[str]] | None = None,
    source: str = "global_editor",
) -> List[EditorialAction]:
    """Accept only scoped structured actions; never accept rewritten prose."""

    allowed = {
        str(section_id): set(unique_strings(list(ids)))
        for section_id, ids in allowed_evidence_by_section.items()
    }
    claims = {
        str(section_id): set(unique_strings(list(ids)))
        for section_id, ids in (claim_ids_by_section or {}).items()
    }
    chart_sections = {
        str(item.get("chart_id")): str(item.get("section_id"))
        for item in figure_manifest
        if isinstance(item, Mapping)
        and item.get("eligible_for_report") is True
        and item.get("chart_id")
        and item.get("section_id")
    }

    result: List[EditorialAction] = []
    seen_ids = set()
    for raw in _actions_payload(value):
        section_id = str(raw.get("target_section", "")).strip()
        action_type = str(raw.get("type", "")).strip()
        instruction = safe_text(raw.get("instruction"), limit=1200)
        if (
            section_id not in allowed
            or action_type not in EDITORIAL_ACTION_TYPES
            or not instruction
            or RAW_URL.search(instruction)
        ):
            continue

        supplied_evidence = unique_strings(raw.get("allowed_evidence_ids", []))
        if any(item_id not in allowed[section_id] for item_id in supplied_evidence):
            # Reject the whole action: silently broadening or partially applying a
            # cross-section request makes the editor's intent ambiguous.
            continue

        chart_id = str(raw.get("chart_id", "")).strip()
        if chart_id and chart_sections.get(chart_id) != section_id:
            continue
        if action_type in {"explain_figure", "place_figure"} and not chart_id:
            continue

        related_claims = [
            item_id
            for item_id in unique_strings(raw.get("related_claim_ids", []))
            if item_id in claims.get(section_id, set())
        ]
        priority = str(raw.get("priority", "major")).lower()
        if priority not in EDITORIAL_PRIORITIES:
            priority = "major"
        action_id = str(raw.get("action_id", "")).strip()
        if not action_id or action_id in seen_ids:
            action_id = stable_id(
                "edit",
                {
                    "target_section": section_id,
                    "type": action_type,
                    "instruction": instruction,
                    "chart_id": chart_id,
                },
            )
        if action_id in seen_ids:
            continue
        seen_ids.add(action_id)
        action: Dict[str, Any] = {
            "action_id": action_id,
            "target_section": section_id,
            "type": action_type,
            "priority": priority,
            "instruction": instruction,
            "related_claim_ids": related_claims,
            "allowed_evidence_ids": supplied_evidence,
            "source": source,
        }
        if chart_id:
            action["chart_id"] = chart_id
        result.append(action)  # type: ignore[arg-type]
    return result
