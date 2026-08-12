"""Tests for DataAnalyst structured-data lifecycle and merge semantics."""

import copy
import importlib.util
import json
import logging
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "data_analyst_merge_test_pkg"


def load_modules():
    root_package = types.ModuleType(PACKAGE)
    root_package.__path__ = [str(ROOT)]
    sys.modules[PACKAGE] = root_package

    agents_package = types.ModuleType(f"{PACKAGE}.agents")
    agents_package.__path__ = [str(ROOT / "agents")]
    sys.modules[agents_package.__name__] = agents_package

    state_spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.state", ROOT / "state.py"
    )
    state_module = importlib.util.module_from_spec(state_spec)
    sys.modules[state_spec.name] = state_module
    state_spec.loader.exec_module(state_module)

    base_module = types.ModuleType(f"{PACKAGE}.agents.base")

    class BaseAgent:
        pass

    base_module.BaseAgent = BaseAgent
    sys.modules[base_module.__name__] = base_module

    analyst_spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.agents.data_analyst", ROOT / "agents" / "data_analyst.py"
    )
    analyst_module = importlib.util.module_from_spec(analyst_spec)
    sys.modules[analyst_spec.name] = analyst_module
    analyst_spec.loader.exec_module(analyst_module)
    return state_module, analyst_module


STATE, ANALYST = load_modules()


class DataAnalystMergeTests(unittest.TestCase):
    def setUp(self):
        self.analyst = ANALYST.DataAnalyst.__new__(ANALYST.DataAnalyst)
        self.analyst.logger = logging.getLogger("test.DataAnalyst")

    def make_state(self):
        return STATE.create_initial_state("中国 AI 市场", "test-session")

    def test_initial_state_contains_persisted_structured_collections(self):
        state = self.make_state()

        self.assertEqual(state["time_series"], [])
        self.assertEqual(state["distributions"], [])

    def test_merge_is_semantic_idempotent_and_preserves_other_sources(self):
        state = self.make_state()
        state["data_points"] = [{
            "id": "scout_random_id",
            "name": "中国AI市场规模",
            "value": 5000,
            "unit": "亿元",
            "year": 2024,
            "source": "IDC",
            "confidence": 0.8,
        }]
        state["insights"] = ["市场规模  增长明显"]

        extracted = {
            "data_points": [
                {
                    "id": "dp_001",
                    "name": " 中国AI市场规模 ",
                    "value": "5000",
                    "unit": "亿元 ",
                    "year": "2024",
                    "source": " idc ",
                },
                {
                    "id": "dp_002",
                    "name": "中国AI市场规模",
                    "value": 5000.0,
                    "unit": "亿元",
                    "year": 2024,
                    "source": "艾瑞咨询",
                },
            ],
            "time_series": [
                {
                    "id": "ts_001",
                    "metric": "AI市场规模",
                    "unit": "亿元",
                    "source": "IDC",
                    "data": [{"year": 2024, "value": 5000}],
                },
                {
                    "id": "totally_different_id",
                    "metric": " ai市场规模 ",
                    "unit": "亿元",
                    "source": "idc",
                    "data": [{"value": "5000", "year": "2024"}],
                },
                {
                    "id": "ts_changed_data",
                    "metric": "AI市场规模",
                    "unit": "亿元",
                    "source": "IDC",
                    "data": [{"year": 2024, "value": 5100}],
                },
            ],
            "distributions": [
                {
                    "id": "dist_001",
                    "name": "市场份额",
                    "year": 2024,
                    "source": "IDC",
                    "data": [{"category": "视觉", "value": 32}],
                },
                {
                    "id": "dist_random",
                    "name": " 市场份额 ",
                    "year": "2024",
                    "source": "idc",
                    "data": [{"value": "32", "category": "视觉"}],
                },
                {
                    "id": "dist_changed_data",
                    "name": "市场份额",
                    "year": 2024,
                    "source": "IDC",
                    "data": [{"category": "视觉", "value": 33}],
                },
            ],
            "insights": [
                "  市场规模 增长明显  ",
                "新增洞察\n内容",
                "新增洞察 内容",
            ],
        }

        self.analyst._merge_extracted_data(state, extracted)
        first_merge = copy.deepcopy(state)
        self.analyst._merge_extracted_data(state, extracted)

        self.assertEqual(state, first_merge)
        self.assertEqual(len(state["data_points"]), 2)
        self.assertEqual(
            {item["source"] for item in state["data_points"]},
            {"IDC", "艾瑞咨询"},
        )
        self.assertEqual(len(state["time_series"]), 2)
        self.assertEqual(len(state["distributions"]), 2)
        self.assertEqual(
            state["insights"],
            ["市场规模  增长明显", "新增洞察\n内容"],
        )

    def test_merge_tolerates_missing_fields_and_bad_item_types(self):
        state = self.make_state()
        del state["time_series"]
        del state["distributions"]

        self.analyst._merge_extracted_data(
            state,
            {
                "data_points": [None, {"name": "有效数据", "value": 1}],
                "time_series": None,
                "distributions": {"not": "a list"},
                "insights": [None, "", "有效洞察"],
            },
        )

        self.assertEqual(len(state["data_points"]), 1)
        self.assertEqual(state["time_series"], [])
        self.assertEqual(state["distributions"], [])
        self.assertEqual(state["insights"], ["有效洞察"])

        del state["time_series"]
        del state["distributions"]
        self.analyst._merge_extracted_data(state, None)
        self.assertEqual(state["time_series"], [])
        self.assertEqual(state["distributions"], [])


class DataAnalystExtractionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.analyst = ANALYST.DataAnalyst.__new__(ANALYST.DataAnalyst)
        self.analyst.logger = logging.getLogger("test.DataAnalyst")

    async def test_extract_data_does_not_modify_research_state(self):
        state = STATE.create_initial_state("中国 AI 市场", "test-session")
        state["facts"] = [{
            "content": "2024 年市场规模为 5000 亿元",
            "source_name": "IDC",
        }]
        state["data_points"] = [{"name": "Scout 数据", "value": 1}]
        state["insights"] = ["Scout 洞察"]
        original_state = copy.deepcopy(state)
        extracted = {
            "data_points": [{"id": "dp_001", "name": "市场规模", "value": 5000}],
            "time_series": [],
            "distributions": [],
            "insights": ["Analyst 洞察"],
        }

        async def fake_call_llm(**_kwargs):
            return "{}"

        self.analyst.call_llm = fake_call_llm
        self.analyst.parse_json_response = lambda _response: extracted

        result = await self.analyst._extract_data(state)

        self.assertIs(result, extracted)
        self.assertEqual(state, original_state)

    async def test_analyze_merges_before_knowledge_graph_and_charts(self):
        state = STATE.create_initial_state("中国 AI 市场", "test-session")
        extracted = {
            "data_points": [],
            "time_series": [{
                "id": "ts_001",
                "metric": "市场规模",
                "unit": "亿元",
                "source": "IDC",
                "data": [{"year": 2024, "value": 5000}],
            }],
            "distributions": [],
            "insights": [],
        }
        calls = []

        async def fake_extract(state_arg):
            self.assertIs(state_arg, state)
            calls.append("extract")
            return extracted

        async def fake_build_knowledge_graph(state_arg):
            calls.append("knowledge_graph")
            self.assertEqual(len(state_arg["time_series"]), 1)
            return {"nodes": [], "edges": []}

        async def fake_generate_charts(state_arg, extracted_arg):
            calls.append("charts")
            self.assertIs(extracted_arg, extracted)
            self.assertEqual(len(state_arg["time_series"]), 1)
            return []

        self.analyst._extract_data = fake_extract
        self.analyst._build_knowledge_graph = fake_build_knowledge_graph
        self.analyst._generate_charts = fake_generate_charts
        self.analyst.add_message = lambda _state, _event, _content: None

        result = await self.analyst._analyze_data(state)

        self.assertIs(result, state)
        self.assertEqual(calls, ["extract", "knowledge_graph", "charts"])
        self.assertEqual(state["time_series"], extracted["time_series"])


class DataAnalystChartTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.analyst = ANALYST.DataAnalyst.__new__(ANALYST.DataAnalyst)
        self.analyst.logger = logging.getLogger("test.DataAnalyst")

    def make_state(self):
        return STATE.create_initial_state("中国 AI 市场", "test-session")

    def test_chart_fallback_excludes_current_business_data(self):
        state = self.make_state()
        duplicate = {
            "id": "state_id",
            "name": "中国AI市场规模",
            "value": 5000,
            "unit": "亿元",
            "year": 2024,
            "source": "IDC",
        }
        supplemental = {
            "id": "state_other",
            "name": "中国AI市场增长率",
            "value": 12,
            "unit": "%",
            "year": 2024,
            "source": "IDC",
        }
        state["data_points"] = [duplicate, supplemental]
        extracted_data_point = {
            "id": "llm_id",
            "name": " 中国AI市场规模 ",
            "value": "5000",
            "unit": "亿元 ",
            "year": "2024",
            "source": " idc ",
        }

        chart_input = self.analyst._prepare_chart_input(
            state,
            {
                "data_points": [extracted_data_point],
                "time_series": [],
                "distributions": [],
            },
        )

        self.assertEqual(chart_input["data_points"], [extracted_data_point])
        self.assertEqual(chart_input["existing_data_points"], [supplemental])

    async def test_state_only_fallback_calls_llm_with_json_and_validates_charts(self):
        state = self.make_state()
        state["data_points"] = [{
            "id": "state_dp",
            "name": "市场规模",
            "value": 5000,
            "unit": "亿元",
            "year": 2024,
            "source": "IDC",
        }]
        captured = {}

        async def fake_call_llm(**kwargs):
            captured.update(kwargs)
            return "fake response"

        self.analyst.call_llm = fake_call_llm
        self.analyst.parse_json_response = lambda _response: {
            "charts": [
                "not an object",
                {"type": "bar", "echarts_option": {}},
                {"title": "缺少类型", "echarts_option": {}},
                {"title": "缺少配置", "type": "bar"},
                {
                    "title": "市场规模",
                    "type": "bar",
                    "echarts_option": {"series": []},
                },
            ]
        }

        with self.assertLogs("test.DataAnalyst", level="WARNING"):
            charts = await self.analyst._generate_charts(
                state,
                {
                    "data_points": [],
                    "time_series": [],
                    "distributions": [],
                },
            )

        self.assertEqual(len(charts), 1)
        self.assertTrue(charts[0]["id"].startswith("chart_"))
        prompt_data = captured["user_prompt"].split(
            "## 可用数据（JSON）\n", 1
        )[1].split("\n\n输入字段语义：", 1)[0]
        decoded_data = json.loads(prompt_data)
        self.assertEqual(decoded_data["data_points"], [])
        self.assertEqual(
            decoded_data["existing_data_points"],
            state["data_points"],
        )
        self.assertNotIn("{'data_points':", prompt_data)

    async def test_non_list_charts_are_filtered(self):
        state = self.make_state()
        state["data_points"] = [{"name": "市场规模", "value": 5000}]

        async def fake_call_llm(**_kwargs):
            return "fake response"

        self.analyst.call_llm = fake_call_llm
        self.analyst.parse_json_response = lambda _response: {
            "charts": {"not": "a list"}
        }

        with self.assertLogs("test.DataAnalyst", level="WARNING"):
            charts = await self.analyst._generate_charts(state, {})

        self.assertEqual(charts, [])


if __name__ == "__main__":
    unittest.main()

