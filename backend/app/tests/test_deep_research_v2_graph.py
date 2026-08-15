"""Isolated tests for the DeepResearch V2 LangGraph orchestration."""

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer

ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"


def load_modules():
    for name, path in [
        ("service", ROOT.parent),
        ("service.deep_research_v2", ROOT),
    ]:
        module = types.ModuleType(name)
        module.__path__ = [str(path)]
        sys.modules[name] = module

    router_pkg = types.ModuleType("router")
    router_pkg.__path__ = []
    sys.modules["router"] = router_pkg
    cancellation = types.ModuleType("service.deep_research_v2.cancellation")
    cancellation.cancelled = False
    cancellation.clear_calls = []
    cancellation.is_research_cancelled = lambda _session_id: cancellation.cancelled

    def clear_cancel_flag(session_id):
        cancellation.clear_calls.append(session_id)
        cancellation.cancelled = False

    cancellation.clear_cancel_flag = clear_cancel_flag
    sys.modules[cancellation.__name__] = cancellation

    checkpoint = types.ModuleType("service.checkpoint_service")
    checkpoint.get_checkpoint_service = lambda: None
    sys.modules[checkpoint.__name__] = checkpoint

    config_pkg = types.ModuleType("config")
    config_pkg.__path__ = []
    sys.modules["config"] = config_pkg
    config = types.ModuleType("config.llm_config")
    config.get_config = lambda: None
    sys.modules[config.__name__] = config

    agents = types.ModuleType("service.deep_research_v2.agents")
    for name in [
        "ChiefArchitect", "CodeWizard", "CriticMaster",
        "DataAnalyst", "DeepScout", "LeadWriter",
    ]:
        setattr(agents, name, type(name, (), {}))
    sys.modules[agents.__name__] = agents

    loaded = {}
    for module_name, filename in [
        ("service.deep_research_v2.state", "state.py"),
        ("service.deep_research_v2.presentation", "presentation.py"),
        ("service.deep_research_v2.graph", "graph.py"),
    ]:
        spec = importlib.util.spec_from_file_location(module_name, ROOT / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        loaded[filename] = module
    return (
        loaded["graph.py"],
        loaded["state.py"],
        loaded["presentation.py"],
        cancellation,
    )


GRAPH, STATE, PRESENTATION, ROUTER = load_modules()


class FakeAgent:
    def __init__(self, name, calls, review_routes=None):
        self.name = name
        self.calls = calls
        self.review_routes = list(review_routes or [])

    async def process(self, state):
        self.calls.append((self.name, state["phase"]))
        get_stream_writer()({"type": "thought", "agent": self.name})
        if self.name == "writer":
            state["final_report"] = "fake report"
        if self.name == "critic":
            route = self.review_routes.pop(0) if self.review_routes else "complete"
            if route == "revise":
                state["phase"] = STATE.ResearchPhase.REVISING.value
                state["iteration"] += 1
            elif route == "re_research":
                state["phase"] = STATE.ResearchPhase.RE_RESEARCHING.value
                state["pending_search_queries"] = ["more evidence"]
                state["iteration"] += 1
            else:
                state["phase"] = STATE.ResearchPhase.COMPLETED.value
        return state


def make_graph(review_routes=None, max_iterations=3):
    graph = GRAPH.DeepResearchGraph.__new__(GRAPH.DeepResearchGraph)
    graph.max_iterations = max_iterations
    graph.session_repository = None
    graph.checkpointer = InMemorySaver()
    calls = []
    graph.architect = FakeAgent("architect", calls)
    graph.scout = FakeAgent("scout", calls)
    graph.data_analyst = FakeAgent("data_analyst", calls)
    graph.wizard = FakeAgent("wizard", calls)
    graph.writer = FakeAgent("writer", calls)
    graph.critic = FakeAgent("critic", calls, review_routes)
    graph.graph = graph._build_langgraph()
    return graph, calls


class DeepResearchGraphTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ROUTER.cancelled = False
        ROUTER.clear_calls.clear()

    async def collect(self, graph, session="test-session", **kwargs):
        return [event async for event in graph.run("query", session, **kwargs)]

    async def test_normal_path_and_custom_stream(self):
        graph, calls = make_graph(["complete"])
        events = await self.collect(graph)
        self.assertEqual(
            [name for name, _ in calls],
            ["architect", "scout", "data_analyst", "wizard", "writer", "critic"],
        )
        self.assertEqual(events[0]["type"], "research_start")
        self.assertIn("thought", [event["type"] for event in events])
        self.assertEqual(events[-1]["type"], "research_complete")
        state = graph.graph.get_state(
            {"configurable": {"thread_id": "test-session"}}
        ).values
        self.assertTrue(state["search_web"])
        self.assertFalse(state["search_local"])

    def test_completion_event_adds_figure_manifest_without_changing_chart_field(self):
        state = STATE.create_initial_state("query", "report-event")
        state["charts"] = [{"id": "chart_1", "echarts_option": {}}]
        state["figure_manifest"] = [{
            "figure_id": "figure_1",
            "chart_id": "chart_1",
            "section_id": "sec_1",
        }]

        event = GRAPH.DeepResearchGraph._research_complete_event(
            state,
            "report-event",
        )

        self.assertEqual(event["type"], "research_complete")
        self.assertIs(event["charts"], state["charts"])
        self.assertIs(event["figure_manifest"], state["figure_manifest"])

    def test_legacy_checkpoint_preserves_missing_manifest_version_signal(self):
        legacy = STATE.create_initial_state("query", "legacy-report")
        legacy.pop("figure_manifest")

        event = GRAPH.DeepResearchGraph._research_complete_event(
            legacy, "legacy-report"
        )
        dto = PRESENTATION.research_state_to_dto(legacy)

        self.assertNotIn("figure_manifest", event)
        self.assertNotIn("figure_manifest", dto)

        current = STATE.create_initial_state("query", "current-report")
        self.assertEqual(
            PRESENTATION.research_state_to_dto(current)["figure_manifest"], []
        )

    async def test_revise_route_returns_to_review(self):
        graph, calls = make_graph(["revise", "complete"])
        await self.collect(graph)
        names = [name for name, _ in calls]
        self.assertEqual(names[-3:], ["critic", "writer", "critic"])
        self.assertEqual(
            calls[-2][1], STATE.ResearchPhase.REVISING.value
        )

    async def test_re_research_route_rewrites_then_reviews(self):
        graph, calls = make_graph(["re_research", "complete"])
        await self.collect(graph)
        names = [name for name, _ in calls]
        self.assertEqual(names[-4:], ["critic", "scout", "writer", "critic"])
        self.assertEqual(
            calls[-3][1], STATE.ResearchPhase.RE_RESEARCHING.value
        )

    async def test_max_iterations_stops_loop(self):
        graph, calls = make_graph(["revise", "revise"], max_iterations=1)
        events = await self.collect(graph)
        self.assertEqual([n for n, _ in calls].count("critic"), 1)
        self.assertIn("warning", [event["type"] for event in events])
        state = graph.graph.get_state(
            {"configurable": {"thread_id": "test-session"}}
        ).values
        self.assertEqual(state["phase"], STATE.ResearchPhase.COMPLETED.value)

    async def test_run_yields_before_graph_finishes(self):
        graph, calls = make_graph(["complete"])
        stream = graph.run("query", "incremental").__aiter__()
        self.assertEqual((await anext(stream))["type"], "research_start")
        self.assertEqual((await anext(stream))["type"], "phase")
        thought = await anext(stream)
        self.assertEqual(thought["type"], "thought")
        self.assertEqual([name for name, _ in calls], ["architect"])
        await stream.aclose()

    async def test_search_modes_and_thread_id(self):
        graph, _ = make_graph(["complete"])
        await self.collect(
            graph, session="thread-42", search_web=False, search_local=True
        )
        state = graph.graph.get_state(
            {"configurable": {"thread_id": "thread-42"}}
        ).values
        self.assertFalse(state["search_web"])
        self.assertTrue(state["search_local"])
        self.assertEqual(state["session_id"], "thread-42")

    async def test_cancellation_during_agent_preserves_result_and_stops_next_agent(self):
        graph, calls = make_graph(["complete"])

        async def cancelling_process(state):
            calls.append(("architect", state["phase"]))
            state["facts"] = [{"claim": "preserved"}]
            ROUTER.cancelled = True
            return state

        graph.architect.process = cancelling_process
        events = await self.collect(graph, session="cancelled")
        event_types = [event["type"] for event in events]
        self.assertEqual([name for name, _ in calls], ["architect"])
        self.assertEqual(event_types.count("research_cancelled"), 1)
        self.assertNotIn("research_complete", event_types)
        state = graph.graph.get_state(
            {"configurable": {"thread_id": "cancelled"}}
        ).values
        self.assertTrue(state["cancelled"])
        self.assertEqual(state["facts"], [{"claim": "preserved"}])
        self.assertFalse(ROUTER.cancelled)
        self.assertEqual(ROUTER.clear_calls, ["cancelled", "cancelled"])

    async def test_cancellation_before_node_skips_agent(self):
        graph, calls = make_graph(["complete"])
        state = STATE.create_initial_state("query", "pre-cancelled")
        state["max_iterations"] = graph.max_iterations
        ROUTER.cancelled = True
        custom_events = []

        async for mode, chunk in graph.graph.astream(
            state,
            config=graph._config("pre-cancelled"),
            stream_mode=["custom", "updates"],
        ):
            if mode == "custom":
                custom_events.append(chunk)

        snapshot = await graph.graph.aget_state(graph._config("pre-cancelled"))
        self.assertEqual(calls, [])
        self.assertTrue(snapshot.values["cancelled"])
        self.assertEqual(
            sum(e["type"] == "research_cancelled" for e in custom_events),
            1,
        )
        ROUTER.cancelled = False

    async def test_cancelled_resume_skips_agents_and_clears_stale_flag(self):
        graph, calls = make_graph(["complete"])

        async def cancelling_process(state):
            calls.append(("architect", state["phase"]))
            ROUTER.cancelled = True
            return state

        graph.architect.process = cancelling_process
        await self.collect(graph, session="cancelled-resume")
        initial_calls = list(calls)
        ROUTER.cancelled = True
        ROUTER.clear_calls.clear()

        events = await self.collect(graph, session="cancelled-resume", resume=True)

        self.assertEqual(calls, initial_calls)
        self.assertEqual(
            [event["type"] for event in events],
            ["research_resumed", "research_cancelled"],
        )
        self.assertFalse(ROUTER.cancelled)
        self.assertEqual(ROUTER.clear_calls, ["cancelled-resume"])

    async def test_resume_completed_thread_does_not_repeat_nodes(self):
        graph, calls = make_graph(["complete"])
        await self.collect(graph, session="resume-thread")
        initial_calls = list(calls)
        events = await self.collect(graph, session="resume-thread", resume=True)
        self.assertEqual(calls, initial_calls)
        self.assertEqual(
            [event["type"] for event in events],
            ["research_resumed", "research_complete"],
        )

    def test_production_graph_rejects_missing_durable_checkpointer(self):
        with self.assertRaises(RuntimeError):
            GRAPH.DeepResearchGraph(checkpointer=None)

    def test_topology_contains_all_required_nodes_and_edges(self):
        graph, _ = make_graph()
        drawable = graph.graph.get_graph()
        nodes = set(drawable.nodes)
        self.assertTrue({
            "plan", "research", "data_analyze", "code_analyze", "write",
            "review", "revise_report", "re_research", "rewrite",
        }.issubset(nodes))
        edges = {(edge.source, edge.target) for edge in drawable.edges}
        for edge in [
            ("plan", "research"),
            ("research", "data_analyze"),
            ("data_analyze", "code_analyze"),
            ("code_analyze", "write"),
            ("write", "review"),
            ("review", "revise_report"),
            ("review", "re_research"),
            ("revise_report", "review"),
            ("re_research", "rewrite"),
            ("rewrite", "review"),
        ]:
            self.assertIn(edge, edges)


if __name__ == "__main__":
    unittest.main()
