"""Tests for the CodeWizard responsibility and structured-data refactor."""

import copy
import importlib.util
import json
import logging
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "code_wizard_test_pkg"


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

    wizard_spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.agents.wizard", ROOT / "agents" / "wizard.py"
    )
    wizard_module = importlib.util.module_from_spec(wizard_spec)
    sys.modules[wizard_spec.name] = wizard_module
    wizard_spec.loader.exec_module(wizard_module)
    return state_module, wizard_module


STATE, WIZARD = load_modules()


class CodeWizardDataTests(unittest.TestCase):
    def setUp(self):
        self.wizard = WIZARD.CodeWizard.__new__(WIZARD.CodeWizard)
        self.wizard.logger = logging.getLogger("test.CodeWizard")

    def make_state(self):
        state = STATE.create_initial_state("中国 AI 市场", "wizard-test")
        state["phase"] = STATE.ResearchPhase.ANALYZING.value
        return state

    def test_time_series_with_two_observations_is_analyzable(self):
        state = self.make_state()
        state["data_points"] = [{"name": "单点", "value": 1}]
        state["time_series"] = [{
            "metric": "市场规模",
            "source": "IDC",
            "data": [
                {"year": 2023, "value": 100},
                {"year": 2024, "value": "120"},
            ],
        }]

        self.assertTrue(self.wizard._has_analyzable_data(state))

    def test_distribution_with_two_items_is_analyzable(self):
        state = self.make_state()
        state["distributions"] = [{
            "name": "市场份额",
            "data": [
                {"category": "A", "value": "32%"},
                {"category": "B", "value": 28},
            ],
        }]

        self.assertTrue(self.wizard._has_analyzable_data(state))

    def test_legacy_chart_business_api_is_removed(self):
        for name in (
            "_generate_charts",
            "_generate_chart_code",
            "_get_section_data",
            "CHART_PROMPT",
            "WORDCLOUD_PROMPT",
            "SANKEY_PROMPT",
            "NETWORK_PROMPT",
        ):
            self.assertFalse(hasattr(WIZARD.CodeWizard, name), name)

        prompt = WIZARD.CodeWizard.ANALYSIS_PROMPT
        self.assertIn("不生成图表", prompt)
        self.assertIn("不调用 plt 或 sns", prompt)
        self.assertIn("不保存 chart.png", prompt)


class CodeWizardProcessTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.wizard = WIZARD.CodeWizard.__new__(WIZARD.CodeWizard)
        self.wizard.logger = logging.getLogger("test.CodeWizard")
        self.wizard.name = "CodeWizard"
        self.wizard.add_message = lambda _state, _event, _content: None

    def make_state(self):
        return STATE.create_initial_state("中国 AI 市场", "wizard-test")

    async def test_wrong_phase_preserves_phase_and_skips_analysis(self):
        state = self.make_state()
        state["phase"] = STATE.ResearchPhase.RESEARCHING.value
        state["data_points"] = [
            {"name": "A", "value": 1},
            {"name": "B", "value": 2},
        ]
        analysis_called = False

        async def fake_analyze(_state):
            nonlocal analysis_called
            analysis_called = True

        self.wizard._analyze_data = fake_analyze
        original_phase = state["phase"]

        result = await self.wizard.process(state)

        self.assertIs(result, state)
        self.assertEqual(state["phase"], original_phase)
        self.assertFalse(analysis_called)

    async def test_no_analyzable_data_does_not_call_llm(self):
        state = self.make_state()
        state["phase"] = STATE.ResearchPhase.ANALYZING.value
        state["data_points"] = [{"name": "单点", "value": 1}]
        state["time_series"] = [{
            "metric": "无效序列",
            "data": [{"year": 2024, "value": "N/A"}],
        }]
        state["distributions"] = [{
            "name": "无效分布",
            "data": [{"category": "A", "value": None}],
        }]
        llm_called = False

        async def fail_call_llm(**_kwargs):
            nonlocal llm_called
            llm_called = True
            raise AssertionError("LLM must not be called")

        self.wizard.call_llm = fail_call_llm

        result = await self.wizard.process(state)

        self.assertIs(result, state)
        self.assertFalse(llm_called)
        self.assertEqual(state["code_executions"], [])

    async def test_success_consumes_all_structured_data_without_adding_charts(self):
        state = self.make_state()
        state["phase"] = STATE.ResearchPhase.ANALYZING.value
        state["data_points"] = [
            {
                "id": "dp1",
                "name": "市场规模",
                "value": 100,
                "unit": "亿元",
                "year": 2023,
                "source": "IDC",
                "category": "market_size",
                "confidence": 0.9,
                "input_evidence_ids": ["f1"],
                "related_sections": ["s1"],
            },
            {
                "id": "dp2",
                "name": "市场规模",
                "value": 120,
                "unit": "亿元",
                "year": 2024,
                "source": "IDC",
                "category": "market_size",
                "confidence": 0.9,
                "input_evidence_ids": ["f2"],
                "related_sections": ["s1"],
            },
        ]
        state["time_series"] = [{
            "id": "ts1",
            "metric": "市场规模",
            "unit": "亿元",
            "source": "IDC",
            "data": [
                {"year": 2023, "value": 100},
                {"year": 2024, "value": 120},
            ],
            "input_evidence_ids": ["f1", "f2"],
            "related_sections": ["s1"],
        }]
        state["distributions"] = [{
            "id": "dist1",
            "name": "市场份额",
            "year": 2024,
            "source": "IDC",
            "data": [
                {"category": "A", "value": 60},
                {"category": "B", "value": 40},
            ],
            "input_evidence_ids": ["f2"],
            "related_sections": ["s1"],
        }]
        state["charts"] = [{"id": "data_analyst_chart"}]
        original_charts = copy.deepcopy(state["charts"])
        captured = {}
        events = []

        code = (
            "values = [100, 120, 150]\n"
            "series = pd.Series(values, dtype='float64')\n"
            "mean_value = series.mean()\n"
            "growth = series.pct_change().dropna() * 100\n"
            "print('均值:', round(mean_value, 2))\n"
            "print('增长率:', growth.round(2).tolist())"
        )

        async def fake_call_llm(**kwargs):
            captured.update(kwargs)
            return "fake response"

        async def fake_execute(executed_code, _state):
            self.assertEqual(executed_code, code)
            return {
                "success": True,
                "output": "均值: 123.33",
                "error": None,
                "charts": ["unexpected chart payload"],
                "retries": 1,
                "final_code": executed_code,
            }

        async def fail_generate_charts(_state):
            raise AssertionError("CodeWizard must not generate charts")

        self.wizard.call_llm = fake_call_llm
        self.wizard.parse_json_response = lambda _response: {
            "analysis_plan": "计算均值和增长率",
            "code": code,
        }
        self.wizard._execute_with_self_correction = fake_execute
        self.wizard._save_debug_log = lambda _step, _content: None
        self.wizard._generate_charts = fail_generate_charts
        self.wizard.add_message = (
            lambda _state, event_type, content: events.append(
                (event_type, content)
            )
        )

        with self.assertLogs("test.CodeWizard", level="WARNING"):
            result = await self.wizard.process(state)

        self.assertIs(result, state)
        self.assertEqual(state["charts"], original_charts)
        self.assertEqual(len(state["code_executions"]), 1)
        execution = state["code_executions"][0]
        self.assertEqual(execution["output"], "均值: 123.33")
        self.assertEqual(execution["retries"], 1)
        self.assertEqual(execution["charts"], [])
        self.assertEqual(len(state["derived_artifacts"]), 1)
        derived = state["derived_artifacts"][0]
        self.assertEqual(derived["input_evidence_ids"], ["f1", "f2"])
        self.assertEqual(derived["related_sections"], ["s1"])
        self.assertEqual(derived["semantic_validation"], "not_performed")
        self.assertFalse(derived["eligible_for_report"])

        prompt_data = captured["user_prompt"].split(
            "## 可用结构化数据（JSON）\n", 1
        )[1].split("\n\n输入包含：", 1)[0]
        decoded = json.loads(prompt_data)
        self.assertEqual(
            set(decoded),
            {"data_points", "time_series", "distributions"},
        )
        self.assertEqual(decoded["data_points"], state["data_points"])
        self.assertEqual(decoded["time_series"], state["time_series"])
        self.assertEqual(decoded["distributions"], state["distributions"])
        self.assertNotIn("{'data_points':", prompt_data)
        self.assertEqual(
            captured["system_prompt"],
            "你是专业的数据分析师，擅长Python数据清洗、统计计算和定量分析。",
        )

        code_results = [
            content for event_type, content in events
            if event_type == "code_result"
        ]
        self.assertEqual(len(code_results), 1)
        self.assertFalse(code_results[0]["has_chart"])


if __name__ == "__main__":
    unittest.main()
