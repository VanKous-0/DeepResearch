"""Regression tests for V2-only execution and legacy checkpoint compatibility."""

import ast
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from typing import Optional


APP = Path(__file__).resolve().parents[1]
ROUTER_PATH = APP / "router" / "research_router.py"


class FakeHTTPException(Exception):
    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class FakeRouter:
    def _decorator(self, *_args, **_kwargs):
        return lambda function: function

    get = post = delete = _decorator


class FakeStreamingResponse:
    def __init__(self, body_iterator, media_type):
        self.body_iterator = body_iterator
        self.media_type = media_type


def parameter_default(default=None, *_args, **_kwargs):
    return default


def load_router_functions(names, extra_namespace):
    tree = ast.parse(
        ROUTER_PATH.read_text(encoding="utf-8"),
        filename=str(ROUTER_PATH),
    )
    selected = [
        node
        for node in tree.body
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
        and node.name in names
    ]
    namespace = {
        "Depends": parameter_default,
        "HTTPException": FakeHTTPException,
        "HTTP_200_OK": 200,
        "HTTP_400_BAD_REQUEST": 400,
        "HTTP_500_INTERNAL_SERVER_ERROR": 500,
        "KnowledgeBaseAccessDenied": RuntimeError,
        "KnowledgeBaseAccessService": types.SimpleNamespace(
            authorize=lambda *_args, **_kwargs: None
        ),
        "Optional": Optional,
        "Query": parameter_default,
        "ResearchRequest": object,
        "Session": object,
        "StreamingResponse": FakeStreamingResponse,
        "User": object,
        "get_current_user": object(),
        "get_current_user_required": object(),
        "get_db": object(),
        "logger": types.SimpleNamespace(
            info=lambda *_args, **_kwargs: None,
            error=lambda *_args, **_kwargs: None,
        ),
        "router": FakeRouter(),
    }
    namespace.update(extra_namespace)
    module = ast.Module(body=selected, type_ignores=[])
    exec(compile(module, str(ROUTER_PATH), "exec"), namespace)
    return namespace


def load_sse_utils():
    spec = importlib.util.spec_from_file_location(
        "sse_utils_under_test",
        APP / "service" / "sse_utils.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeRequest:
    def __init__(self, version=None):
        self.query = "v2 only"
        self.session_id = "stream-session"
        self.max_iterations = 2
        self.knowledge_base_id = None
        self.kb_name = None
        self.search_web = True
        self.search_local = False
        self.search_modes = ["web"]
        if version is not None:
            self.version = version

    def get_search_web(self):
        return True

    def get_search_local(self):
        return False


class V2OnlyStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_post_stream_always_uses_v2_even_with_legacy_version_extra(self):
        calls = []

        class FakeV2Service:
            async def research(self, **kwargs):
                calls.append(kwargs)
                yield 'data: {"type": "research_start"}\n\n'

        namespace = load_router_functions(
            {"stream_research"},
            {
                "format_sse_event": load_sse_utils().format_sse_event,
                "get_research_service_v2": lambda: FakeV2Service(),
            },
        )
        stream_research = namespace["stream_research"]

        for version in (None, "v1"):
            response = await stream_research(
                FakeRequest(version=version),
                current_user=types.SimpleNamespace(id="owner"),
                db=object(),
            )
            events = [event async for event in response.body_iterator]
            self.assertEqual(
                events,
                ['data: {"type": "research_start"}\n\n'],
            )

        self.assertEqual(len(calls), 2)
        self.assertTrue(all(call["query"] == "v2 only" for call in calls))

    async def test_router_error_is_valid_sse_json(self):
        class FailingV2Service:
            async def research(self, **_kwargs):
                if False:
                    yield None
                raise RuntimeError('boom "quoted"')

        namespace = load_router_functions(
            {"stream_research"},
            {
                "format_sse_event": load_sse_utils().format_sse_event,
                "get_research_service_v2": lambda: FailingV2Service(),
            },
        )
        response = await namespace["stream_research"](
            FakeRequest(),
            current_user=None,
            db=object(),
        )
        events = [event async for event in response.body_iterator]

        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].startswith("data: "))
        payload = json.loads(events[0][len("data: ") :].strip())
        self.assertEqual(payload["type"], "error")
        self.assertEqual(payload["content"], 'boom "quoted"')

    def test_no_v1_execution_imports_or_request_field_remain(self):
        router_text = ROUTER_PATH.read_text(encoding="utf-8")
        service_init = (APP / "service" / "__init__.py").read_text(encoding="utf-8")
        production_text = router_text + "\n" + service_init

        for forbidden in (
            "ResearchService",
            "research_stream",
            "service.dr_g",
            "ReActController",
            "create_default_tools",
            "ToolExecutor",
            "create_tool_executor",
            "bind_tools_to_controller",
            "SmartDataAnalyzer",
            "create_smart_analyzer",
            "ChartGenerator",
            "create_chart_generator",
        ):
            self.assertNotIn(forbidden, production_text)

        tree = ast.parse(router_text)
        request_model = next(
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ResearchRequest"
        )
        fields = {
            node.target.id
            for node in request_model.body
            if isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
        }
        self.assertNotIn("version", fields)

        for filename in (
            "dr_g.py",
            "react_controller.py",
            "tool_executor.py",
            "smart_analyzer.py",
            "chart_generator.py",
        ):
            self.assertFalse((APP / "service" / filename).exists())

        for filename in (
            "checkpoint_service.py",
            "text2sql_service.py",
            "database_explorer.py",
        ):
            self.assertTrue((APP / "service" / filename).exists())


class LegacyStore:
    def __init__(self):
        self.records = {}

    def load_full_checkpoint(self, session_id):
        record = self.records.get(session_id)
        return dict(record) if record else None

    def get_checkpoint_info(self, session_id):
        record = self.records.get(session_id)
        if not record:
            return None
        return {
            key: value
            for key, value in record.items()
            if key not in {"state_json", "ui_state_json", "final_report"}
        }

    def list_checkpoints(self, user_id=None, status=None, limit=20):
        records = [
            self.get_checkpoint_info(session_id)
            for session_id in self.records
        ]
        records = [
            record
            for record in records
            if (not user_id or record["user_id"] == user_id)
            and (not status or record["status"] == status)
        ]
        return records[:limit]

    def delete_checkpoint(self, session_id):
        return self.records.pop(session_id, None) is not None


class FakeRepository:
    def __init__(self):
        self.records = {}

    async def aget_session(self, session_id):
        record = self.records.get(session_id)
        return dict(record) if record else None


class FakeGraph:
    def __init__(self):
        self.states = {}

    async def get_latest_state(self, session_id):
        state = self.states.get(session_id)
        return dict(state) if state else None


class FakeResearchService:
    def __init__(self):
        self.session_repository = FakeRepository()
        self.graph = FakeGraph()
        self.deleted_sessions = []

    async def get_session(self, session_id):
        metadata = self.session_repository.records.get(session_id)
        state = self.graph.states.get(session_id)
        if not metadata or not state:
            return None
        return {**state, "metadata": dict(metadata)}

    async def list_sessions(self, user_id=None, status=None, limit=20):
        records = [
            dict(record)
            for record in self.session_repository.records.values()
            if (not user_id or record["user_id"] == user_id)
            and (not status or record["status"] == status)
        ]
        return records[:limit]

    async def delete_session(self, session_id):
        self.deleted_sessions.append(session_id)
        self.session_repository.records.pop(session_id, None)
        self.graph.states.pop(session_id, None)

    async def research(self, **_kwargs):
        if False:
            yield None


class LegacyCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.owner = types.SimpleNamespace(id="owner")
        self.intruder = types.SimpleNamespace(id="intruder")
        self.legacy = LegacyStore()
        self.service = FakeResearchService()

        checkpoint_module = types.ModuleType("service.checkpoint_service")
        checkpoint_module.get_checkpoint_service = lambda: self.legacy
        self.previous_service = sys.modules.get("service")
        self.previous_checkpoint = sys.modules.get("service.checkpoint_service")
        if self.previous_service is None:
            service_module = types.ModuleType("service")
            service_module.__path__ = []
            sys.modules["service"] = service_module
        sys.modules["service.checkpoint_service"] = checkpoint_module

        self.namespace = load_router_functions(
            {
                "_legacy_completed_dto",
                "_require_owned_research_session",
                "delete_checkpoint",
                "get_checkpoint",
                "list_checkpoints",
                "resume_research",
            },
            {
                "get_research_service_v2": lambda: self.service,
                "research_state_to_dto": (
                    lambda state, metadata=None: {
                        **state,
                        "metadata": dict(metadata or {}),
                    }
                ),
            },
        )

    async def asyncTearDown(self):
        if self.previous_checkpoint is None:
            sys.modules.pop("service.checkpoint_service", None)
        else:
            sys.modules["service.checkpoint_service"] = self.previous_checkpoint
        if self.previous_service is None:
            sys.modules.pop("service", None)

    def add_legacy(self, session_id, owner_id="owner"):
        self.legacy.records[session_id] = {
            "session_id": session_id,
            "user_id": owner_id,
            "query": "legacy query",
            "phase": "completed",
            "iteration": 1,
            "status": "completed",
            "state_json": {"facts": [{"claim": "legacy fact"}]},
            "ui_state_json": {},
            "final_report": "legacy report",
        }

    def add_v2(self, session_id, owner_id="owner"):
        self.service.session_repository.records[session_id] = {
            "thread_id": session_id,
            "session_id": session_id,
            "user_id": owner_id,
            "query": "v2 query",
            "title": "v2 query",
            "status": "completed",
        }
        self.service.graph.states[session_id] = {
            "session_id": session_id,
            "query": "v2 query",
            "phase": "completed",
        }

    async def test_legacy_get_list_resume_rejection_and_real_delete(self):
        self.add_legacy("legacy-only")

        fetched = await self.namespace["get_checkpoint"](
            "legacy-only", self.owner
        )
        self.assertTrue(fetched["success"])
        self.assertTrue(fetched["checkpoint"]["metadata"]["legacy"])
        self.assertEqual(
            fetched["checkpoint"]["facts"],
            [{"claim": "legacy fact"}],
        )

        listed = await self.namespace["list_checkpoints"](
            None, None, 20, self.owner
        )
        self.assertEqual(
            [item["session_id"] for item in listed["checkpoints"]],
            ["legacy-only"],
        )

        with self.assertRaises(FakeHTTPException) as raised:
            await self.namespace["resume_research"](
                "legacy-only", self.owner
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("legacy_unresumable", raised.exception.detail)

        deleted = await self.namespace["delete_checkpoint"](
            "legacy-only", self.owner
        )
        self.assertEqual(deleted["deleted_sources"], ["legacy"])
        self.assertNotIn("legacy-only", self.legacy.records)

        listed_after = await self.namespace["list_checkpoints"](
            None, None, 20, self.owner
        )
        self.assertEqual(listed_after["checkpoints"], [])
        with self.assertRaises(FakeHTTPException) as missing:
            await self.namespace["get_checkpoint"](
                "legacy-only", self.owner
            )
        self.assertEqual(missing.exception.status_code, 404)

    async def test_v2_delete_and_dual_record_policy(self):
        self.add_v2("v2-only")
        deleted_v2 = await self.namespace["delete_checkpoint"](
            "v2-only", self.owner
        )
        self.assertEqual(deleted_v2["deleted_sources"], ["v2"])
        self.assertNotIn(
            "v2-only", self.service.session_repository.records
        )
        self.assertNotIn("v2-only", self.service.graph.states)

        self.add_v2("dual")
        self.add_legacy("dual")
        deleted_dual = await self.namespace["delete_checkpoint"](
            "dual", self.owner
        )
        self.assertEqual(
            deleted_dual["deleted_sources"],
            ["v2", "legacy"],
        )
        self.assertNotIn("dual", self.service.session_repository.records)
        self.assertNotIn("dual", self.service.graph.states)
        self.assertNotIn("dual", self.legacy.records)

    async def test_legacy_delete_preserves_ownership(self):
        self.add_legacy("private")

        with self.assertRaises(FakeHTTPException) as raised:
            await self.namespace["delete_checkpoint"](
                "private", self.intruder
            )
        self.assertEqual(raised.exception.status_code, 404)
        self.assertIn("private", self.legacy.records)


if __name__ == "__main__":
    unittest.main()
