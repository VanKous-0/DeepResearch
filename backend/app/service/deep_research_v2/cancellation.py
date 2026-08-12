"""DeepResearch cancellation flags shared by the router and LangGraph nodes."""

from core.redis_client import cache

CANCEL_KEY_PREFIX = "research:cancel:"


def is_research_cancelled(session_id: str) -> bool:
    cancel_key = f"{CANCEL_KEY_PREFIX}{session_id}"
    result = cache.get(cancel_key)
    return result is not None and result.get("cancelled", False)


def clear_cancel_flag(session_id: str) -> None:
    cache.delete(f"{CANCEL_KEY_PREFIX}{session_id}")

