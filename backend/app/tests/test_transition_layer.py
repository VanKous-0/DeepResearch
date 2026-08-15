"""Regression tests for the constrained LLM transition layer."""

import copy
import importlib.util
import json
import logging
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "transition_layer_test_pkg"


def load_modules():
    root_package = types.ModuleType(PACKAGE)
    root_package.__path__ = [str(ROOT)]
    sys.modules[PACKAGE] = root_package
    agents_package = types.ModuleType(f"{PACKAGE}.agents")
    agents_package.__path__ = [str(ROOT / "agents")]
    sys.modules[agents_package.__name__] = agents_package

    loaded = {}
    for name, filename in (
        ("state", "state.py"),
        ("transition_layer", "transition_layer.py"),
        ("transition_generator", "transition_generator.py"),
        ("quality_pipeline", "quality_pipeline.py"),
    ):
        spec = importlib.util.spec_from_file_location(
            f"{PACKAGE}.{name}", ROOT / filename
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[name] = module

    base_module = types.ModuleType(f"{PACKAGE}.agents.base")

    class BaseAgent:
        def add_message(self, state, event_type, content):
            state.setdefault("_test_messages", []).append((event_type, content))

        @staticmethod
        def parse_json_response(response):
            if isinstance(response, dict):
                return response
            return json.loads(response)

    base_module.BaseAgent = BaseAgent
    sys.modules[base_module.__name__] = base_module

    for name in ("writer", "critic"):
        spec = importlib.util.spec_from_file_location(
            f"{PACKAGE}.agents.{name}", ROOT / "agents" / f"{name}.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[name] = module
    return loaded


MODULES = load_modules()
STATE = MODULES["state"]
LAYER = MODULES["transition_layer"]
GENERATOR = MODULES["transition_generator"]
PIPELINE = MODULES["quality_pipeline"]
WRITER = MODULES["writer"]
CRITIC = MODULES["critic"]


def section(section_id, title):
    return {
        "id": section_id,
        "title": title,
        "description": f"{title}的写作目标",
        "section_type": "mixed",
        "status": "drafted",
    }


class TransitionLayerTests(unittest.IsolatedAsyncioTestCase):
    def make_state(self, count=3):
        state = STATE.create_initial_state("测试主题", "transition-test")
        ids = ["s1", "s2", "s3", "s4"][:count]
        titles = ["市场概况", "竞争格局", "产业趋势", "风险展望"][:count]
        state["outline"] = [
            section(section_id, title)
            for section_id, title in zip(ids, titles)
        ]
        state["draft_sections"] = {
            section_id: f"BODY-{letter}"
            for section_id, letter in zip(ids, ["A", "B", "C", "D"])
        }
        state["section_provenance"] = {
            section_id: {"evidence_ids": []} for section_id in ids
        }
        return state

    @staticmethod
    def make_writer():
        writer = WRITER.LeadWriter.__new__(WRITER.LeadWriter)
        writer.name = "LeadWriter"
        writer.logger = logging.getLogger("test.transition.writer")
        writer.context_builder = PIPELINE.SectionContextBuilder()
        return writer

    @staticmethod
    def make_critic():
        critic = CRITIC.CriticMaster.__new__(CRITIC.CriticMaster)
        critic.name = "CriticMaster"
        critic.logger = logging.getLogger("test.transition.critic")
        critic.context_builder = PIPELINE.SectionContextBuilder()
        return critic

    @staticmethod
    def transition_response(content):
        return json.dumps({"transition": content}, ensure_ascii=False)

    async def test_a_section_body_remains_byte_for_byte_immutable(self):
        state = self.make_state(2)
        state["draft_sections"]["s1"] = "市场规模为523亿元，同比增长18.7%"
        original = state["draft_sections"]["s1"].encode("utf-8")
        writer = self.make_writer()

        async def fake_llm(**_kwargs):
            return self.transition_response("在市场概况分析之后，下文转向竞争格局。")

        writer.call_llm = fake_llm
        await GENERATOR.refresh_transitions(writer, state)
        PIPELINE.assemble_report(state)

        self.assertEqual(state["draft_sections"]["s1"].encode("utf-8"), original)

    async def test_b_transitions_are_inserted_in_adjacency_order(self):
        state = self.make_state(3)
        writer = self.make_writer()
        responses = iter(
            [
                "概况分析至此，下文转向竞争格局。",
                "在竞争格局的基础上，下一部分讨论产业趋势。",
            ]
        )

        async def fake_llm(**_kwargs):
            return self.transition_response(next(responses))

        writer.call_llm = fake_llm
        await GENERATOR.refresh_transitions(writer, state)
        PIPELINE.assemble_report(state)
        report = state["final_report"]

        self.assertEqual(set(state["report_transitions"]), {"s1->s2", "s2->s3"})
        positions = [
            report.index("BODY-A"),
            report.index("概况分析至此"),
            report.index("BODY-B"),
            report.index("在竞争格局的基础上"),
            report.index("BODY-C"),
        ]
        self.assertEqual(positions, sorted(positions))

    async def test_c_transition_has_no_factual_authority(self):
        for unsafe in (
            "<script>alert(x)</script>",
            "<a href=javascript:alert(x)>click</a>",
            "file:///etc/passwd",
            "随后讨论这一趋势 [[chart:abc]]。",
        ):
            self.assertIsNone(LAYER.validate_transition_content(unsafe))

        state = self.make_state(3)
        state["references"] = [{"id": "source_keep", "url": "https://real.example"}]
        state["facts"] = [{"id": "fact_keep", "content": "keep"}]
        state["section_provenance"]["s1"] = {"evidence_ids": ["fact_keep"]}
        references_before = copy.deepcopy(state["references"])
        facts_before = copy.deepcopy(state["facts"])
        provenance_before = copy.deepcopy(state["section_provenance"])
        writer = self.make_writer()
        responses = iter(
            [
                self.transition_response("平稳承接前文，下一部分转换讨论重点。"),
                self.transition_response(
                    "新增事实见 https://evil.example [[evidence:invented]]"
                ),
            ]
        )

        async def fake_llm(**_kwargs):
            return next(responses)

        writer.call_llm = fake_llm
        await GENERATOR.refresh_transitions(writer, state)

        self.assertEqual(state["references"], references_before)
        self.assertEqual(state["facts"], facts_before)
        self.assertEqual(state["section_provenance"], provenance_before)
        self.assertEqual(set(state["report_transitions"]), {"s1->s2"})
        self.assertNotIn(
            "http",
            " ".join(
                item["content"] for item in state["report_transitions"].values()
            ),
        )

    async def test_d_generation_failure_degrades_to_sections_only(self):
        state = self.make_state(3)
        bodies_before = copy.deepcopy(state["draft_sections"])
        writer = self.make_writer()
        call_count = 0

        async def fake_llm(**_kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return "{invalid-json"
            raise RuntimeError("transition model unavailable")

        writer.call_llm = fake_llm
        await GENERATOR.refresh_transitions(writer, state)
        PIPELINE.assemble_report(state)

        self.assertEqual(state["draft_sections"], bodies_before)
        self.assertEqual(state["report_transitions"], {})
        for body in bodies_before.values():
            self.assertIn(body, state["final_report"])

    async def test_e_targeted_section_revision_invalidates_only_adjacent_pairs(self):
        state = self.make_state(4)
        writer = self.make_writer()
        initial = iter(
            [
                "概况之后转向竞争格局。",
                "格局分析之后讨论产业趋势。",
                "趋势分析之后进入风险展望。",
            ]
        )

        async def initial_llm(**_kwargs):
            return self.transition_response(next(initial))

        writer.call_llm = initial_llm
        await GENERATOR.refresh_transitions(writer, state)
        unaffected_before = copy.deepcopy(state["report_transitions"]["s3->s4"])
        section_bodies_before = copy.deepcopy(state["draft_sections"])
        state["facts"] = [
            {
                "id": "f2",
                "content": "第二章修订依据",
                "source_name": "机构",
                "source_url": "https://real.example/f2",
                "related_sections": ["s2"],
            }
        ]
        state["section_provenance"]["s2"] = {"evidence_ids": ["f2"]}
        state["critic_feedback"] = [
            {
                "id": "issue_s2",
                "target_section": "s2",
                "issue_type": "logic_error",
                "severity": "major",
                "description": "局部修订第二章",
                "suggestion": "修订",
                "status": "OPEN",
                "resolved": False,
                "history": [],
            }
        ]
        transition_prompts = []

        async def revision_llm(*, user_prompt, **_kwargs):
            if "目标章节" in user_prompt:
                return json.dumps(
                    {
                        "revised_content": "BODY-B-REVISED [[evidence:f2]]",
                        "used_evidence_ids": ["f2"],
                        "addressed_issue_ids": ["issue_s2"],
                    }
                )
            if "相邻章节的受限上下文" in user_prompt:
                transition_prompts.append(user_prompt)
                if '"id": "s1"' in user_prompt:
                    return self.transition_response("概况之后衔接修订后的竞争格局。")
                return self.transition_response("修订后的格局继续引向产业趋势。")
            return json.dumps({})

        writer.call_llm = revision_llm
        await writer._revise_report(state)

        self.assertEqual(len(transition_prompts), 2)
        self.assertEqual(
            state["report_transitions"]["s3->s4"], unaffected_before
        )
        self.assertEqual(
            state["draft_sections"]["s1"], section_bodies_before["s1"]
        )
        self.assertEqual(
            state["draft_sections"]["s3"], section_bodies_before["s3"]
        )
        self.assertEqual(
            state["draft_sections"]["s4"], section_bodies_before["s4"]
        )
        self.assertIn("BODY-B-REVISED", state["draft_sections"]["s2"])

    async def test_transition_only_issue_regenerates_no_section_body(self):
        state = self.make_state(2)
        writer = self.make_writer()

        async def initial_llm(**_kwargs):
            return self.transition_response("概况之后转向竞争格局。")

        writer.call_llm = initial_llm
        await GENERATOR.refresh_transitions(writer, state)
        PIPELINE.assemble_report(state)
        bodies_before = copy.deepcopy(state["draft_sections"])
        critic = self.make_critic()
        unit_ids = [unit["id"] for unit in critic._artifact_units(state)]
        self.assertIn("transition:s1->s2", unit_ids)
        state["critic_feedback"] = [
            {
                "id": "issue_transition",
                "target_section": "transition:s1->s2",
                "issue_type": "logic_error",
                "severity": "minor",
                "description": "过渡生硬",
                "suggestion": "重新生成",
                "status": "OPEN",
                "resolved": False,
                "history": [],
            }
        ]

        async def revision_llm(*, user_prompt, **_kwargs):
            if "相邻章节的受限上下文" in user_prompt:
                return self.transition_response("承接概况分析，下文自然转向竞争格局。")
            return json.dumps({})

        writer.call_llm = revision_llm
        await writer._revise_report(state)

        self.assertEqual(state["draft_sections"], bodies_before)
        self.assertEqual(state["critic_feedback"][0]["status"], "ADDRESSED")
        self.assertIn(
            "承接概况分析", state["report_transitions"]["s1->s2"]["content"]
        )


if __name__ == "__main__":
    unittest.main()
