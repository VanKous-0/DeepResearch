"""Small, execution-agnostic helpers for Server-Sent Event responses."""

import json
import logging
from typing import Any, Dict


logger = logging.getLogger(__name__)


def _json_default(value: Any):
    if isinstance(value, set):
        return list(value)
    if isinstance(value, Exception):
        return str(value)
    raise TypeError(f"Type {type(value)} not serializable")


def format_sse_event(event: Dict[str, Any]) -> str:
    """Serialize one event as a complete, valid SSE data frame."""

    try:
        payload = json.dumps(
            event,
            default=_json_default,
            ensure_ascii=False,
        )
    except Exception as exc:
        logger.error("Failed to serialize SSE event: %s", exc)
        payload = json.dumps(
            {"type": "error", "content": f"Serialization error: {exc}"},
            ensure_ascii=False,
        )
    return f"data: {payload}\n\n"
