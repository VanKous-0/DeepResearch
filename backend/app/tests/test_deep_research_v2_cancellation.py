"""Focused tests for DeepResearch V2 cancellation authorization and Redis flags."""

import ast
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock


APP = Path(__file__).resolve().parents[1]


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeRouter:
    def post(self, *_args, **_kwargs):
        return lambda function: function


def load_router_cancellation_functions(runtime, request_cancel):
    source_path = APP / "router" / "research_router.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    selected = [
        node
        for node in tree.body
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
        and node.name in {"cancel_research", "_require_owned_research_session"}
    ]
    module = ast.Module(body=selected, type_ignores=[])
    namespace = {
        "Depends": lambda dependency: dependency,
        "HTTPException": FakeHTTPException,
        "HTTP_200_OK": 200,
        "HTTP_500_INTERNAL_SERVER_ERROR": 500,
        "User": object,
        "get_current_user_required": object(),
        "get_deep_research_runtime": lambda: runtime,
        "logger": types.SimpleNamespace(
            info=lambda *_args: None,
            error=lambda *_args: None,
        ),
        "request_cancel": request_cancel,
        "router": FakeRouter(),
    }
    exec(compile(module, str(source_path), "exec"), namespace)
    return namespace


class FakeRepository:
    def __init__(self, owner_id):
        self.owner_id = owner_id
        self.status_updates = []

    async def aget_session(self, _session_id):
        return {"user_id": self.owner_id}

    async def aupdate_status(self, session_id, status):
        self.status_updates.append((session_id, status))


class CancellationAuthorizationTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_owner_can_request_cancellation_or_mutate_status(self):
        repository = FakeRepository("owner")
        service = types.SimpleNamespace(session_repository=repository)
        runtime = types.SimpleNamespace(service=service)
        cancel_calls = []

        def request_cancel(session_id):
            cancel_calls.append(session_id)
            return True

        previous_service = sys.modules.get("service")
        if previous_service is None:
            service_module = types.ModuleType("service")
            service_module.__path__ = []
            sys.modules["service"] = service_module

        checkpoint_module = types.ModuleType("service.checkpoint_service")
        checkpoint_module.get_checkpoint_service = lambda: types.SimpleNamespace(
            get_checkpoint_info=lambda _session_id: None
        )
        previous_checkpoint = sys.modules.get("service.checkpoint_service")
        sys.modules["service.checkpoint_service"] = checkpoint_module
        try:
            namespace = load_router_cancellation_functions(runtime, request_cancel)
            cancel_research = namespace["cancel_research"]

            response = await cancel_research(
                "owned-session", types.SimpleNamespace(id="owner")
            )
            self.assertTrue(response["success"])
            self.assertEqual(cancel_calls, ["owned-session"])
            self.assertEqual(
                repository.status_updates, [("owned-session", "paused")]
            )

            with self.assertRaises(FakeHTTPException) as raised:
                await cancel_research(
                    "owned-session", types.SimpleNamespace(id="intruder")
                )
            self.assertEqual(raised.exception.status_code, 404)
            self.assertEqual(cancel_calls, ["owned-session"])
            self.assertEqual(
                repository.status_updates, [("owned-session", "paused")]
            )
        finally:
            if previous_checkpoint is None:
                sys.modules.pop("service.checkpoint_service", None)
            else:
                sys.modules["service.checkpoint_service"] = previous_checkpoint
            if previous_service is None:
                sys.modules.pop("service", None)


def load_redis_client_module():
    fake_redis = types.ModuleType("redis")
    fake_redis.ConnectionPool = lambda **_kwargs: object()
    fake_redis.Redis = lambda **_kwargs: object()
    previous_redis = sys.modules.get("redis")
    sys.modules["redis"] = fake_redis
    try:
        spec = importlib.util.spec_from_file_location(
            "redis_client_under_test", APP / "core" / "redis_client.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if previous_redis is None:
            sys.modules.pop("redis", None)
        else:
            sys.modules["redis"] = previous_redis


class RedisCancellationLifecycleTests(unittest.TestCase):
    def test_redis_set_supports_persistent_and_keeps_default_ttl(self):
        module = load_redis_client_module()
        cache = module.RedisCache.__new__(module.RedisCache)
        cache.client = Mock()

        self.assertTrue(cache.set("persistent", {"cancelled": True}, expire=None))
        cache.client.set.assert_called_once_with(
            "persistent", json.dumps({"cancelled": True}, ensure_ascii=False)
        )
        cache.client.setex.assert_not_called()

        cache.client.reset_mock()
        self.assertTrue(cache.set("default", {"value": 1}))
        cache.client.setex.assert_called_once_with(
            "default", 3600, json.dumps({"value": 1}, ensure_ascii=False)
        )
        cache.client.set.assert_not_called()

    def test_cancellation_request_uses_persistent_flag(self):
        calls = []

        class FakeCache:
            def set(self, key, value, expire=3600):
                calls.append((key, value, expire))
                return True

        core_module = sys.modules.get("core")
        previous_redis_client = sys.modules.get("core.redis_client")
        if core_module is None:
            core_module = types.ModuleType("core")
            core_module.__path__ = [str(APP / "core")]
            sys.modules["core"] = core_module
            remove_core = True
        else:
            remove_core = False

        redis_client_module = types.ModuleType("core.redis_client")
        redis_client_module.cache = FakeCache()
        sys.modules["core.redis_client"] = redis_client_module
        try:
            spec = importlib.util.spec_from_file_location(
                "cancellation_under_test",
                APP / "service" / "deep_research_v2" / "cancellation.py",
            )
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            if previous_redis_client is None:
                sys.modules.pop("core.redis_client", None)
            else:
                sys.modules["core.redis_client"] = previous_redis_client
            if remove_core:
                sys.modules.pop("core", None)

        self.assertTrue(module.request_cancel("session-1"))
        self.assertEqual(
            calls,
            [("research:cancel:session-1", {"cancelled": True}, None)],
        )


if __name__ == "__main__":
    unittest.main()
