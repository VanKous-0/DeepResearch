"""Deterministic permission checks for Writer V2 model outputs."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Mapping

from ..content_safety import RAW_URL, sanitize_model_markdown
from ..quality_pipeline import (
    CitationResolver,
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


def numeric_authority_for_records(records: Iterable[Mapping[str, Any]]) -> set[str]:
    """Union of reportable numeric tokens across evidence records.

    Shared by the writer (section-level authority) and the final-artifact
    revalidation gate, so both layers use the exact same production
    projection.
    """
    result: set[str] = set()
    for record in records:
        result.update(reportable_numeric_tokens(record))
    return result


def lineage_numeric_authority(resolver: CitationResolver, item_id: str) -> set[str]:
    """Numbers authorized by one cited evidence item and its lineage."""
    tokens: set[str] = set()
    for record in lineage_records(resolver, item_id):
        tokens.update(reportable_numeric_tokens(record))
    return tokens


_SPAN_MARKER = re.compile(r"\[\[evidence:([^\]]+)\]\]")


_METRIC_SUFFIXES = (
    "渗透率",
    "集中度",
    "增长率",
    "指数",
    "规模",
    "份额",
    "占比",
    "收入",
    "利润",
    "人数",
    "增速",
    "价格",
    "产量",
    "销量",
    "率",
)
_CONNECTORS = (
    "提升至",
    "增长至",
    "达到",
    "升至",
    "降至",
    "为",
    "达",
    "约",
    "是",
    "至",
    "左右",
    "超过",
    "不足",
)
_UNIT_ALIASES = {"％": "%"}
_YEAR_RE = re.compile(r"(?:19|20)\d{2}年")
_CLAIM_NUMBER = re.compile(
    r"(?<![A-Za-z0-9_])-?\d[\d,]*(?:\.\d+)?"
)
_CLAIM_UNIT = re.compile(
    r"\s*(％|%|亿美元|万美元|亿元人民币|亿元|万亿元|万元|万人|万个|个百分点|美元|欧元|人民币|点|元)?"
)
_METRIC_PREFIX_LEN = 2


def _extract_attr(before: str) -> str:
    """Extract the metric word ending a numeric claim.

    Takes the rightmost metric-suffix occurrence and the (up to) two Chinese
    characters before it, e.g. ``本地行业报告亦显示市场规模1280`` -> ``市场规模``,
    ``市场增长率为12.5`` -> ``增长率``.  This keeps the attribute local to the
    number instead of absorbing the full leading context.
    """
    best_pos = -1
    best_suffix = ""
    for suffix in sorted(_METRIC_SUFFIXES, key=len, reverse=True):
        pos = before.rfind(suffix)
        if pos > best_pos:
            best_pos = pos
            best_suffix = suffix
    if best_pos < 0:
        return ""
    start = max(0, best_pos - _METRIC_PREFIX_LEN)
    return before[start : best_pos + len(best_suffix)]


def normalize_unit(value: Any) -> str:
    text = str(value or "").strip()
    for alias, canonical in _UNIT_ALIASES.items():
        text = text.replace(alias, canonical)
    return text


def _attr_core(attr: Any) -> str:
    """Normalize a metric attribute to a comparable core word.

    Strips leading comparison particles (较/比/同比…), embedded years, and a
    trailing metric suffix (率/规模/指数…) so that e.g. ``增长率`` and
    ``市场增长`` share the core ``增长`` while ``利润`` stays distinct.
    """
    text = str(attr or "").strip("，。、； ")
    text = _YEAR_RE.sub("", text)
    for particle in ("同比", "环比", "较", "比", "与", "相对", "显示", "达到"):
        if text.startswith(particle):
            text = text[len(particle):]
            break
    for suffix in sorted(_METRIC_SUFFIXES, key=len, reverse=True):
        if text.endswith(suffix) and len(text) > len(suffix):
            text = text[: -len(suffix)]
            break
    return text.strip("，。、； ")


def structured_numeric_claims(value: Any) -> List[Dict[str, Any]]:
    """Extract (attr, value, unit, year) claims from a record or prose span.

    Two sources are combined:
    * structured fields (``name``/``metric`` + ``value`` + ``unit`` + ``year``,
      and ``data`` rows such as time-series ``{"year": …, "value": …}``);
    * a deterministic, general pattern over reportable free text
      (``content``/``output``): an attribute word ending in a metric suffix,
      an optional connector, a number, and an optional unit.

    This is the structured supplement for semantic numeric binding; it is a
    general production rule, never keyed to specific case IDs or texts.
    """
    claims: List[Dict[str, Any]] = []

    def add(attr: Any, value: Any, unit: Any, year: Any) -> None:
        try:
            float(str(value).replace(",", "").replace("％", "").replace("%", ""))
        except (TypeError, ValueError):
            return
        claims.append(
            {
                "attr": str(attr or "").strip(),
                "value": str(value),
                "unit": normalize_unit(unit),
                "year": str(year) if year not in (None, "") else None,
            }
        )

    if isinstance(value, Mapping):
        name = value.get("name") or value.get("metric") or value.get("label")
        if name and value.get("value") is not None:
            add(name, value["value"], value.get("unit", ""), value.get("year"))
        data = value.get("data")
        if isinstance(data, list):
            for datum in data:
                if not isinstance(datum, Mapping):
                    continue
                if "value" in datum:
                    add(
                        value.get("name") or value.get("metric") or "",
                        datum["value"],
                        value.get("unit", ""),
                        datum.get("year"),
                    )
        for key in ("content", "output"):
            text = value.get(key)
            if isinstance(text, str) and text:
                claims.extend(structured_numeric_claims(text))
        return claims

    if not isinstance(value, str):
        return claims

    text = unicodedata.normalize("NFKC", str(value))
    # Marker IDs are opaque tokens, never numeric claims (same stripping rule
    # as factual_numeric_tokens).
    text = EVIDENCE_MARKER.sub("", text)
    text = CHART_MARKER.sub("", text)
    year_positions = [
        (match.start(), match.group(0).removesuffix("年"))
        for match in re.finditer(r"(?:19|20)\d{2}年", text)
    ]
    for match in _CLAIM_NUMBER.finditer(text):
        value_start = match.start()
        value_end = match.end()
        # A number that is part of a year marker (``2024年``) is a date, not a
        # value claim.
        if text[value_end : value_end + 1] == "年":
            continue
        unit_match = _CLAIM_UNIT.match(text, value_end)
        unit = unit_match.group(1) or "" if unit_match else ""
        year = None
        for position, year_value in year_positions:
            if position < value_start:
                year = year_value
            else:
                break
        add(
            _extract_attr(text[:value_start]),
            match.group(0),
            unit,
            year,
        )
    return claims


def claim_supported(
    claim: Mapping[str, Any],
    evidence_claims: Sequence[Mapping[str, Any]],
) -> bool:
    """True when a claim's value binds compatibly with some evidence claim.

    Compatibility requires: same normalized value, and no CONFLICT on any
    dimension the claim asserts — unit, year, or attribute (metric).  A claim
    that does not assert a dimension (attr/unit/year empty) never conflicts on
    it, keeping the rule conservative against unknown structure.
    """
    value_token = _normalize_numeric_token(str(claim.get("value", "")))
    for candidate in evidence_claims:
        if _normalize_numeric_token(str(candidate.get("value", ""))) != value_token:
            continue
        unit_c = normalize_unit(claim.get("unit", ""))
        unit_e = normalize_unit(candidate.get("unit", ""))
        if unit_c and unit_e and unit_c != unit_e:
            continue
        year_c = claim.get("year")
        year_e = candidate.get("year")
        if (
            year_c not in (None, "")
            and year_e not in (None, "")
            and str(year_c) != str(year_e)
        ):
            continue
        attr_c = _attr_core(claim.get("attr", ""))
        attr_e = _attr_core(candidate.get("attr", ""))
        if attr_c and attr_e and not (
            attr_c == attr_e or attr_c in attr_e or attr_e in attr_c
        ):
            continue
        return True
    return False


def lineage_semantic_claims(
    resolver: CitationResolver, item_id: str
) -> List[Dict[str, Any]]:
    """Structured numeric claims across an item and its full lineage."""
    claims: List[Dict[str, Any]] = []
    for record in lineage_records(resolver, item_id):
        claims.extend(structured_numeric_claims(record))
    return claims


def lineage_records(
    resolver: CitationResolver, item_id: str
) -> List[Mapping[str, Any]]:
    """Evidence records reachable from ``item_id`` (cycle-safe)."""
    records: List[Mapping[str, Any]] = []
    visiting: set[str] = set()

    def walk(current_id: str) -> None:
        if not current_id or current_id in visiting:
            return
        visiting.add(current_id)
        item = resolver.evidence_by_id(current_id)
        if item is not None:
            records.append(item)
            for parent_id in item.get("input_evidence_ids", []) or []:
                walk(str(parent_id))

    walk(item_id)
    return records


def marker_local_unsupported_numbers(
    state: Mapping[str, Any],
    content: str,
    section_authority: set[str],
    resolver: CitationResolver | None = None,
    section_claims: Sequence[Mapping[str, Any]] | None = None,
) -> set[str]:
    """Numeric tokens whose claim-local citation attribution is invalid.

    The prose between a marker and the previous marker is attributed to that
    marker: its numbers must be authorized by the cited evidence item and its
    lineage. Numbers from evidence A presented under a marker for evidence B
    are rejected even when both belong to the section union. Trailing prose
    without any marker falls back to section-level authority.

    Beyond plain token presence, marker-attributed spans are also checked for
    semantic binding: every parseable (attr, value, unit, year) claim in the
    span must be compatible with at least one claim of the cited evidence
    lineage (Patch C). A number that exists in the evidence but is bound to
    the wrong metric / unit / year is therefore rejected.

    Shared by the writer and the final-artifact revalidation gate so that the
    publish-time check applies the identical production rule.
    """
    if resolver is None:
        resolver = CitationResolver(state)
    authority_cache: Dict[str, set[str]] = {}
    claims_cache: Dict[str, List[Mapping[str, Any]]] = {}
    unsupported: set[str] = set()
    spans: List[tuple[str, str]] = []
    last_end = 0
    for match in _SPAN_MARKER.finditer(content):
        spans.append((content[last_end : match.start()], match.group(1).strip()))
        last_end = match.end()
    spans.append((content[last_end:], ""))

    for span, item_id in spans:
        tokens = factual_numeric_tokens(span)
        if item_id:
            if item_id not in authority_cache:
                authority_cache[item_id] = lineage_numeric_authority(
                    resolver, item_id
                )
                claims_cache[item_id] = lineage_semantic_claims(
                    resolver, item_id
                )
            allowed = authority_cache[item_id]
            if claims_cache[item_id]:
                for claim in structured_numeric_claims(span):
                    if not claim_supported(claim, claims_cache[item_id]):
                        unsupported.add(
                            _normalize_numeric_token(str(claim["value"]))
                        )
        else:
            allowed = section_authority
            if section_claims:
                for claim in structured_numeric_claims(span):
                    if not claim_supported(claim, section_claims):
                        unsupported.add(
                            _normalize_numeric_token(str(claim["value"]))
                        )
        if not tokens:
            continue
        unsupported.update(tokens - allowed)
    return unsupported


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
