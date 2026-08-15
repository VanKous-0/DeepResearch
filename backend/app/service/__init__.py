"""Lazy public exports for shared application services."""

from importlib import import_module


_EXPORTS = {
    "DocumentService": (".document_service", "DocumentService"),
    "ServiceConfig": (".config", "ServiceConfig"),
    "WebSearchService": (".web_search_service", "WebSearchService"),
    "ChatService": (".chat_service", "ChatService"),
    "SessionService": (".session_service", "SessionService"),
    "PolicySearchService": (".policy_search_service", "PolicySearchService"),
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc

    value = getattr(import_module(module_name, __name__), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
