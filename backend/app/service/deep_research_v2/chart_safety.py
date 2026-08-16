"""Deterministic safety and truth checks for model-authored ECharts JSON."""

from __future__ import annotations

import base64
import binascii
import math
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Mapping


_TOP_LEVEL_KEYS = {
    "animation",
    "animationDuration",
    "animationEasing",
    "aria",
    "backgroundColor",
    "color",
    "dataZoom",
    "dataset",
    "grid",
    "legend",
    "radar",
    "series",
    "textStyle",
    "title",
    "tooltip",
    "visualMap",
    "xAxis",
    "yAxis",
}
_FORBIDDEN_KEYS = {
    "__proto__",
    "constructor",
    "formatter",
    "graphic",
    "href",
    "image",
    "link",
    "prototype",
    "toolbox",
    "url",
}
_SERIES_TYPES = {
    "bar",
    "graph",
    "line",
    "pie",
    "radar",
    "sankey",
    "scatter",
}
_UNSAFE_STRING = re.compile(
    r"[<>\x00-\x08\x0b\x0c\x0e-\x1f]|"
    r"(?:javascript|vbscript|data|file):|(?:https?:)?//",
    re.IGNORECASE,
)
_NUMBER_IN_TEXT = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+|\.\d+)"
    r"(?:\.\d+)?(?:[eE][-+]?\d+)?(?:%|％)?"
)
_DROP = object()
_MAX_DEPTH = 14
_MAX_NODES = 6000
_MAX_ARRAY_ITEMS = 2500
_MAX_STRING_CHARS = 4000
_MAX_IMAGE_BASE64_CHARS = 12_000_000


def sanitize_echarts_option(value: Any) -> Dict[str, Any] | None:
    """Return a bounded JSON clone with executable/HTML surfaces removed."""

    if not isinstance(value, Mapping):
        return None
    budget = [0]

    def clean(item: Any, depth: int, *, top_level: bool = False) -> Any:
        budget[0] += 1
        if budget[0] > _MAX_NODES or depth > _MAX_DEPTH:
            return _DROP
        if item is None or isinstance(item, bool):
            return item
        if isinstance(item, (int, float)):
            return item if not isinstance(item, float) or math.isfinite(item) else _DROP
        if isinstance(item, str):
            if len(item) > _MAX_STRING_CHARS or _UNSAFE_STRING.search(item):
                return _DROP
            return item
        if isinstance(item, (list, tuple)):
            if len(item) > _MAX_ARRAY_ITEMS:
                return _DROP
            result = []
            for child in item:
                safe_child = clean(child, depth + 1)
                if safe_child is not _DROP:
                    result.append(safe_child)
            return result
        if not isinstance(item, Mapping):
            return _DROP

        result: Dict[str, Any] = {}
        for raw_key, child in item.items():
            if not isinstance(raw_key, str):
                continue
            key = raw_key.strip()
            lowered = key.casefold()
            if not key or (top_level and key not in _TOP_LEVEL_KEYS):
                continue
            if lowered in _FORBIDDEN_KEYS or lowered.startswith("on"):
                continue
            safe_child = clean(child, depth + 1)
            if safe_child is not _DROP:
                result[key] = safe_child
        return result

    sanitized = clean(value, 0, top_level=True)
    if not isinstance(sanitized, dict):
        return None
    tooltip = sanitized.get("tooltip")
    if isinstance(tooltip, dict):
        tooltip.update(
            {
                "renderMode": "richText",
                "enterable": False,
                "appendToBody": False,
            }
        )
    return sanitized


def _series_list(option: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    value = option.get("series", [])
    if isinstance(value, Mapping):
        value = [value]
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def has_structural_chart_data(option: Mapping[str, Any], chart_type: Any) -> bool:
    """Require a supported series with a real, non-empty data payload."""

    expected = "bar" if str(chart_type) == "horizontal_bar" else str(chart_type)
    if expected not in _SERIES_TYPES:
        return False
    series = _series_list(option)
    if not series:
        return False
    for item in series:
        series_type = str(item.get("type") or expected)
        if series_type not in _SERIES_TYPES:
            return False
        data = item.get("data")
        if isinstance(data, list) and data:
            continue
        if series_type in {"graph", "sankey"}:
            nodes = item.get("nodes")
            links = item.get("links")
            if isinstance(nodes, list) and nodes and isinstance(links, list):
                continue
        return False
    return True


def _scalar(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            return None
        if not number.is_finite():
            return None
        return f"n:{format(number.normalize(), 'f')}"
    if isinstance(value, str):
        text = " ".join(value.strip().casefold().split())
        if not text:
            return None
        try:
            number = Decimal(text.replace(",", "").rstrip("%％"))
        except InvalidOperation:
            return f"s:{text}"
        if number.is_finite():
            return f"n:{format(number.normalize(), 'f')}"
    return None


def _collect_payload_scalars(value: Any, result: Counter[str]) -> None:
    if isinstance(value, str):
        scalar = _scalar(value)
        if scalar is not None:
            result[scalar] += 1
        for match in _NUMBER_IN_TEXT.finditer(value):
            numeric = _scalar(match.group(0).replace(",", "").rstrip("%％"))
            if numeric is not None:
                result[numeric] += 1
        return
    scalar = _scalar(value)
    if scalar is not None:
        result[scalar] += 1
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_payload_scalars(item, result)
    elif isinstance(value, Mapping):
        for key in (
            "category",
            "date",
            "label",
            "metric",
            "name",
            "period",
            "value",
            "values",
            "x",
            "y",
            "year",
        ):
            if key in value:
                _collect_payload_scalars(value[key], result)


def _authorized_record_scalars(
    records: Iterable[Mapping[str, Any]],
) -> Counter[str]:
    result: Counter[str] = Counter()
    for record in records:
        for key in (
            "content",
            "data",
            "date",
            "metric",
            "name",
            "output",
            "period",
            "series",
            "unit",
            "value",
            "values",
            "year",
        ):
            if key in record:
                _collect_payload_scalars(record[key], result)
    return result


_PAIR_CATEGORY_KEYS = ("category", "date", "label", "name", "year", "period")
_PAIR_VALUE_KEYS = ("value", "values")


def _pairs_from_mapping(item: Mapping[str, Any]) -> List[tuple[str, str]]:
    """Bind every category-like key to every value-like key of one datum.

    A structured datum such as ``{"year": 2020, "value": 3200}`` or
    ``{"category": "计算机视觉", "value": 32}`` yields normalized
    (category, value) pair signatures that preserve the binding.
    """
    pairs: List[tuple[str, str]] = []
    for category_key in _PAIR_CATEGORY_KEYS:
        if category_key not in item:
            continue
        category = _scalar(item[category_key])
        if category is None:
            continue
        for value_key in _PAIR_VALUE_KEYS:
            if value_key not in item:
                continue
            value = _scalar(item[value_key])
            if value is not None:
                pairs.append((category, value))
    return pairs


def _collect_payload_pairs(
    value: Any, result: Counter[tuple[str, str]]
) -> None:
    if isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, Mapping):
                for pair in _pairs_from_mapping(item):
                    result[pair] += 1
            _collect_payload_pairs(item, result)
    elif isinstance(value, Mapping):
        for key in (
            "content",
            "data",
            "date",
            "metric",
            "name",
            "output",
            "period",
            "series",
            "unit",
            "value",
            "values",
            "year",
        ):
            if key in value:
                _collect_payload_pairs(value[key], result)


def _authorized_record_pairs(
    records: Iterable[Mapping[str, Any]],
) -> Counter[tuple[str, str]]:
    result: Counter[tuple[str, str]] = Counter()
    for record in records:
        _collect_payload_pairs(record, result)
    return result


def _axis_data(option: Mapping[str, Any]) -> Iterable[Any]:
    for key in ("xAxis", "yAxis"):
        axes = option.get(key, [])
        if isinstance(axes, Mapping):
            axes = [axes]
        if not isinstance(axes, list):
            continue
        for axis in axes:
            if isinstance(axis, Mapping) and isinstance(axis.get("data"), list):
                yield axis["data"]


def chart_data_matches_records(
    option: Mapping[str, Any], records: Iterable[Mapping[str, Any]]
) -> bool:
    """Verify every plotted value/label is present in selected source records.

    Pair-aware: axis categories are bound to their series values by index,
    and pie/name+value items are bound by label, so a swapped or re-bound
    (category, value) pair is rejected even when every scalar is authorized.
    Multiplicity is preserved on both scalars and pairs, so a chart may not
    repeat a value more often than the records contain it. When neither side
    carries structured pairs the legacy scalar-subset check applies, and
    graph/sankey payloads keep scalar-set semantics.
    """

    records = list(records)
    authorized_scalars = _authorized_record_scalars(records)
    authorized_pairs = _authorized_record_pairs(records)
    plotted_scalars: Counter[str] = Counter()
    plotted_pairs: Counter[tuple[str, str]] = Counter()
    axis_lists = list(_axis_data(option))
    category_axis = axis_lists[0] if axis_lists else []

    for series in _series_list(option):
        series_type = str(series.get("type"))
        if series_type in {"graph", "sankey"}:
            _collect_payload_scalars(series.get("nodes"), plotted_scalars)
            _collect_payload_scalars(series.get("links"), plotted_scalars)
            continue
        data = series.get("data")
        if isinstance(data, list) and data and all(
            isinstance(item, Mapping) for item in data
        ):
            for item in data:
                pairs = _pairs_from_mapping(item)
                if pairs:
                    plotted_pairs.update(pairs)
                    for category, value in pairs:
                        plotted_scalars[category] += 1
                        plotted_scalars[value] += 1
                else:
                    _collect_payload_scalars(item, plotted_scalars)
        elif isinstance(data, list):
            for index, item in enumerate(data):
                if index < len(category_axis):
                    category = _scalar(category_axis[index])
                    value = _scalar(item)
                    if category is not None and value is not None:
                        plotted_pairs[(category, value)] += 1
                _collect_payload_scalars(item, plotted_scalars)

    for item in category_axis:
        _collect_payload_scalars(item, plotted_scalars)

    if not plotted_scalars:
        return False
    if plotted_scalars - authorized_scalars:
        return False
    if authorized_pairs and plotted_pairs and (
        plotted_pairs - authorized_pairs
    ):
        return False
    return True


def valid_base64_image(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    encoded = value.strip()
    if encoded.startswith("data:") or len(encoded) > _MAX_IMAGE_BASE64_CHARS:
        return False
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return False
    return (
        raw.startswith(b"\x89PNG\r\n\x1a\n")
        or raw.startswith(b"\xff\xd8\xff")
        or (raw.startswith(b"RIFF") and raw[8:12] == b"WEBP")
    )
