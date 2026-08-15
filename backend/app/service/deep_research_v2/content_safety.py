"""Safety boundary for Markdown authored by report-stage language models."""

from __future__ import annotations

import html
import re
from typing import Any, Dict, List


RAW_URL = re.compile(
    r"(?:(?:https?|file|javascript|data|vbscript|local):|www\.|//)"
    r"[^\s)\]}]+",
    re.IGNORECASE,
)
_MARKDOWN_IMAGE = re.compile(r"!\[([^\]\n]*)\]\([^\n]*\)")
_MARKDOWN_LINK = re.compile(r"(?<!!)\[([^\]\n]+)\]\([^\n]*\)")
_REFERENCE_LINK = re.compile(r"\[([^\]\n]+)\]\[[^\]\n]*\]")
_REFERENCE_DEFINITION = re.compile(r"(?m)^\s*\[[^\]\n]+\]:\s*\S+.*$")
_RAW_HTML = re.compile(
    r"<!--[\s\S]*?-->|</?[A-Za-z][^>]*>", re.MULTILINE
)


def sanitize_model_markdown(
    value: Any, *, reject_urls: bool = True
) -> Dict[str, Any]:
    """Remove every model-authored link/image and neutralize raw HTML.

    Citation links are intentionally not accepted here. Report stages may emit
    only opaque evidence/chart markers; the deterministic composer adds trusted
    canonical links afterwards.
    """

    content = value if isinstance(value, str) else ""
    unsafe_markup: List[str] = []
    for pattern in (
        _MARKDOWN_IMAGE,
        _MARKDOWN_LINK,
        _REFERENCE_LINK,
        _REFERENCE_DEFINITION,
        _RAW_HTML,
    ):
        unsafe_markup.extend(match.group(0) for match in pattern.finditer(content))

    sanitized = _MARKDOWN_IMAGE.sub(
        lambda match: f"[image omitted: {match.group(1)}]", content
    )
    sanitized = _MARKDOWN_LINK.sub(lambda match: match.group(1), sanitized)
    sanitized = _REFERENCE_LINK.sub(lambda match: match.group(1), sanitized)
    sanitized = _REFERENCE_DEFINITION.sub("", sanitized)
    sanitized = _RAW_HTML.sub(
        lambda match: html.escape(match.group(0), quote=True), sanitized
    )

    raw_urls = list(dict.fromkeys(RAW_URL.findall(sanitized)))
    if reject_urls and raw_urls:
        sanitized = RAW_URL.sub("[removed URL]", sanitized)
    return {
        "content": sanitized,
        "raw_urls": raw_urls,
        "unsafe_markup": list(dict.fromkeys(unsafe_markup)),
        "valid": not unsafe_markup and (not reject_urls or not raw_urls),
    }
