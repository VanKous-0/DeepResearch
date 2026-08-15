"""PostgreSQL durability tests using isolated fake Agents and test thread IDs."""

import asyncio
import importlib.util
import json
import sys
import unittest
import types
import uuid
from pathlib import Path

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP.parents[1]))
core_package = types.ModuleType("core")
core_package.__path__ = [str(APP / "core")]
sys.modules["core"] = core_package

from core.database import CHECKPOINT_DATABASE_URL, SessionLocal, engine
from models.research import ResearchCheckpoint, ResearchSession

# Load repository before the isolated graph test installs lightweight service stubs.
repo_spec = importlib.util.spec_from_file_location(
    "research_session_repository_under_test",
    APP / "service" / "research_session_repository.py",
)
repo_module = importlib.util.module_from_spec(repo_spec)
repo_spec.loader.exec_module(repo_module)
ResearchSessionRepository = repo_module.ResearchSessionRepository

from backend.app.tests import test_deep_research_v2_graph as phase_one

GRAPH = phase_one.GRAPH
STATE = phase_one.STATE
FakeAgent = phase_one.FakeAgent
from service.deep_research_v2.presentation import research_state_to_dto

ResearchSession.__table__.create(bind=engine, checkfirst=True)


async def open_saver():
    pool = AsyncConnectionPool(
        CHECKPOINT_DATABASE_URL,
        min_size=1,
        max_size=3,
        open=False,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
        },
    )
    await pool.open(wait=True)
    saver = AsyncPostgresSaver(pool)
    await saver.setup()
    return pool, saver


def make_graph(saver, review_routes=None, repository=None, max_iterations=3):
    graph = GRAPH.DeepResearchGraph.__new__(GRAPH.DeepResearchGraph)
    graph.max_iterations = max_iterations
    graph.session_repository = repository
    graph.checkpointer = saver
    calls = []
    graph.architect = FakeAgent("architect", calls)
    graph.scout = FakeAgent("scout", calls)
    graph.data_analyst = FakeAgent("data_analyst", calls)
    graph.wizard = FakeAgent("wizard", calls)
    graph.writer = FakeAgent("writer", calls)
    graph.critic = FakeAgent("critic", calls, review_routes)
    graph.graph = graph._build_langgraph()
    return graph, calls


async def restart_worker(stage, thread_id):
    pool, saver = await open_saver()
    graph, calls = make_graph(saver, ["complete"])
    try:
        if stage == "A":
            graph.graph = graph._build_langgraph(interrupt_after=["research"])
            state = STATE.create_initial_state("process restart query", thread_id)
            state["max_iterations"] = graph.max_iterations
            async for _ in graph.graph.astream(
                state,
                config=graph._config(thread_id),
                stream_mode=["custom", "updates"],
            ):
                pass
            snapshot = await graph.graph.aget_state(graph._config(thread_id))
            print(json.dumps({"calls": calls, "next": list(snapshot.next)}))
        else:
            events = [event async for event in graph.run("ignored", thread_id, resume=True)]
            print(json.dumps({"calls": calls, "events": [e["type"] for e in events]}))
            await saver.adelete_thread(thread_id)
    finally:
        await pool.close()


class PostgresPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def thread_id(self, label):
        return f"test-dr-{label}-{uuid.uuid4().hex}"

    async def cleanup_thread(self, saver, thread_id, repository=None):
        await saver.adelete_thread(thread_id)
        if repository:
            await repository.adelete_session(thread_id)

    async def test_setup_compile_state_history_and_custom_stream(self):
        thread_id = self.thread_id("setup")
        pool, saver = await open_saver()
        graph, calls = make_graph(saver, ["complete"])
        try:
            events = [event async for event in graph.run("query", thread_id)]
            state = await graph.get_latest_state(thread_id)
            history = await graph.get_state_history(thread_id, limit=50)
            self.assertEqual(state["session_id"], thread_id)
            self.assertEqual(state["phase"], STATE.ResearchPhase.COMPLETED.value)
            self.assertGreater(len(history), 5)
            self.assertIn("thought", [event["type"] for event in events])
            self.assertEqual(calls[0][0], "architect")

            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        SELECT tablename FROM pg_tables
                        WHERE schemaname = 'public'
                          AND tablename LIKE 'checkpoint%'
                        """
                    )
                    tables = {row["tablename"] for row in await cur.fetchall()}
            self.assertTrue(
                {"checkpoint_migrations", "checkpoints", "checkpoint_blobs",
                 "checkpoint_writes"}.issubset(tables)
            )
        finally:
            await self.cleanup_thread(saver, thread_id)
            await pool.close()

    async def test_writer_v2_fields_survive_postgres_checkpoint_round_trip(self):
        thread_id = self.thread_id("writer-v2")
        expected = {
            "report_plan": {
                "version": "writer_v2",
                "thesis": "durable thesis",
                "sections": [{"section_id": "sec_1"}],
            },
            "report_plan_digest": "plan-digest",
            "report_editorial_actions": [{
                "action_id": "action_1",
                "target_section": "sec_1",
                "type": "strengthen_bridge",
            }],
            "figure_manifest": [{
                "figure_id": "figure_1",
                "chart_id": "chart_1",
                "section_id": "sec_1",
                "input_evidence_ids": ["fact_1"],
            }],
            "report_section_summaries": {"sec_1": "compact summary"},
            "report_composition_metadata": {
                "version": "writer_v2",
                "section_order": ["sec_1"],
            },
        }

        pool_a, saver_a = await open_saver()
        graph_a, calls_a = make_graph(saver_a, ["complete"])

        async def persist_writer_v2_fields(state):
            calls_a.append(("writer", state["phase"]))
            state.update(expected)
            state["charts"] = [{
                "id": "chart_1",
                "title": "durable chart",
                "type": "bar",
                "echarts_option": {"series": []},
                "input_evidence_ids": ["fact_1"],
            }]
            return state

        graph_a.writer.process = persist_writer_v2_fields
        try:
            await self._drain(graph_a.run("writer v2 query", thread_id))
        finally:
            await pool_a.close()

        # A new pool/saver/compiled graph proves restoration is not in-memory.
        pool_b, saver_b = await open_saver()
        graph_b, _ = make_graph(saver_b, ["complete"])
        try:
            restored = await graph_b.get_latest_state(thread_id)
            for field, value in expected.items():
                self.assertEqual(restored[field], value)
            json.dumps(
                {field: restored[field] for field in expected},
                ensure_ascii=False,
                allow_nan=False,
            )

            dto = research_state_to_dto(restored)
            self.assertEqual(dto["charts"], restored["charts"])
            self.assertEqual(dto["figure_manifest"], expected["figure_manifest"])
        finally:
            await self.cleanup_thread(saver_b, thread_id)
            await pool_b.close()

    async def test_incomplete_thread_resumes_after_pool_and_graph_recreation(self):
        thread_id = self.thread_id("restart")
        pool_a, saver_a = await open_saver()
        graph_a, calls_a = make_graph(saver_a, ["complete"])
        blocker = asyncio.Event()

        async def blocked_data_analysis(state):
            calls_a.append(("data_analyst", state["phase"]))
            await blocker.wait()
            return state

        graph_a.data_analyst.process = blocked_data_analysis
        stream = graph_a.run("query", thread_id).__aiter__()
        try:
            while True:
                event = await anext(stream)
                if event.get("type") == "phase" and event.get("phase") == "analyzing":
                    break
            await stream.aclose()
            before = await graph_a.graph.aget_state(graph_a._config(thread_id))
            history = await graph_a.get_state_history(thread_id, 10)
            self.assertIn("data_analyze", history[0]["next"])
            self.assertEqual(
                [name for name, _ in calls_a],
                ["architect", "scout", "data_analyst"],
            )
        finally:
            await pool_a.close()

        # A completely new pool, saver and compiled graph simulate process restart.
        pool_b, saver_b = await open_saver()
        graph_b, calls_b = make_graph(saver_b, ["complete"])
        try:
            events = [
                event
                async for event in graph_b.run("ignored", thread_id, resume=True)
            ]
            self.assertEqual(events[0]["type"], "research_resumed")
            self.assertEqual(
                [name for name, _ in calls_b],
                ["data_analyst", "wizard", "writer", "critic"],
            )
            self.assertNotIn("architect", [name for name, _ in calls_b])
            self.assertNotIn("scout", [name for name, _ in calls_b])
        finally:
            await self.cleanup_thread(saver_b, thread_id)
            await pool_b.close()

    async def test_completed_resume_does_not_rerun_agents_across_instances(self):
        thread_id = self.thread_id("completed")
        pool_a, saver_a = await open_saver()
        graph_a, _ = make_graph(saver_a, ["complete"])
        try:
            async for _ in graph_a.run("query", thread_id):
                pass
        finally:
            await pool_a.close()

        pool_b, saver_b = await open_saver()
        graph_b, calls_b = make_graph(saver_b, ["complete"])
        try:
            events = [
                event
                async for event in graph_b.run("ignored", thread_id, resume=True)
            ]
            self.assertEqual(calls_b, [])
            self.assertEqual(
                [event["type"] for event in events],
                ["research_resumed", "research_complete"],
            )
        finally:
            await self.cleanup_thread(saver_b, thread_id)
            await pool_b.close()

    async def test_real_python_process_restart(self):
        thread_id = self.thread_id("process")

        async def run_worker(stage):
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                str(Path(__file__).resolve()),
                "--restart-worker",
                stage,
                thread_id,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await process.communicate()
            if process.returncode:
                self.fail(stderr.decode() or stdout.decode())
            lines = [line for line in stdout.decode().splitlines() if line.startswith("{")]
            return json.loads(lines[-1])

        first = await run_worker("A")
        second = await run_worker("B")
        self.assertIn("data_analyze", first["next"])
        self.assertEqual(
            [name for name, _ in first["calls"]],
            ["architect", "scout"],
        )
        self.assertEqual(
            [name for name, _ in second["calls"]],
            ["data_analyst", "wizard", "writer", "critic"],
        )
        self.assertNotIn("architect", [name for name, _ in second["calls"]])

    async def test_revise_and_research_loops_are_persisted(self):
        pool, saver = await open_saver()
        revise_id = self.thread_id("revise")
        research_id = self.thread_id("reresearch")
        revise_graph, revise_calls = make_graph(saver, ["revise", "complete"])
        research_graph, research_calls = make_graph(
            saver, ["re_research", "complete"]
        )
        try:
            await asyncio.gather(
                phase_one.DeepResearchGraphTests.collect(
                    phase_one.DeepResearchGraphTests(), revise_graph, revise_id
                ),
                phase_one.DeepResearchGraphTests.collect(
                    phase_one.DeepResearchGraphTests(), research_graph, research_id
                ),
            )
            self.assertEqual(
                [name for name, _ in revise_calls][-3:],
                ["critic", "writer", "critic"],
            )
            self.assertEqual(
                [name for name, _ in research_calls][-4:],
                ["critic", "scout", "writer", "critic"],
            )
            self.assertGreater(len(await revise_graph.get_state_history(revise_id)), 8)
            self.assertGreater(
                len(await research_graph.get_state_history(research_id)), 9
            )
        finally:
            await self.cleanup_thread(saver, revise_id)
            await self.cleanup_thread(saver, research_id)
            await pool.close()

    async def test_concurrent_threads_are_isolated(self):
        pool, saver = await open_saver()
        first = self.thread_id("one")
        second = self.thread_id("two")
        graph_one, _ = make_graph(saver, ["complete"])
        graph_two, _ = make_graph(saver, ["complete"])
        try:
            await asyncio.gather(
                self._drain(graph_one.run("first query", first)),
                self._drain(graph_two.run("second query", second)),
            )
            one = await graph_one.get_latest_state(first)
            two = await graph_two.get_latest_state(second)
            self.assertEqual(one["query"], "first query")
            self.assertEqual(two["query"], "second query")
            self.assertNotEqual(one["session_id"], two["session_id"])
        finally:
            await self.cleanup_thread(saver, first)
            await self.cleanup_thread(saver, second)
            await pool.close()

    async def _drain(self, stream):
        async for _ in stream:
            pass

    async def test_cancellation_and_business_projection_without_legacy_state(self):
        thread_id = self.thread_id("business")
        pool, saver = await open_saver()
        repository = ResearchSessionRepository()
        graph, calls = make_graph(saver, ["complete"], repository=repository)

        async def cancel_after_plan(state):
            calls.append(("architect", state["phase"]))
            phase_one.ROUTER.cancelled = True
            return state

        graph.architect.process = cancel_after_plan
        try:
            events = [event async for event in graph.run("owned query", thread_id)]
            state = await graph.get_latest_state(thread_id)
            metadata = await repository.aget_session(thread_id)
            recent = await repository.alist_sessions(limit=100)

            self.assertTrue(state["cancelled"])
            self.assertEqual(metadata["status"], "paused")
            self.assertIn(thread_id, {item["thread_id"] for item in recent})
            self.assertIn("research_cancelled", [e["type"] for e in events])
            self.assertEqual([name for name, _ in calls], ["architect"])
            self.assertEqual(
                [e["type"] for e in events].count("research_cancelled"), 1
            )
            self.assertFalse(phase_one.ROUTER.cancelled)

            db = SessionLocal()
            try:
                legacy_count = (
                    db.query(ResearchCheckpoint)
                    .filter(ResearchCheckpoint.session_id == thread_id)
                    .count()
                )
            finally:
                db.close()
            self.assertEqual(legacy_count, 0)
            dto = research_state_to_dto(dict(state), metadata)
            self.assertIn("research_steps", dto)
            self.assertIn("search_results", dto)
            self.assertIn("charts", dto)
            self.assertNotIn("state_json", dto)
            self.assertNotIn("ui_state_json", dto)
        finally:
            phase_one.ROUTER.cancelled = False
            await self.cleanup_thread(saver, thread_id, repository)
            await pool.close()


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--restart-worker":
        asyncio.run(restart_worker(sys.argv[2], sys.argv[3]))
    else:
        unittest.main()
