"""Regression tests for DeepResearch Report Quality Pipeline V2."""

import importlib.util
import json
import logging
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "report_quality_test_pkg"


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

    for name in ("writer", "critic", "scout"):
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
PIPELINE = MODULES["quality_pipeline"]
WRITER = MODULES["writer"]
CRITIC = MODULES["critic"]
SCOUT = MODULES["scout"]


def section(section_id, title):
    return {
        "id": section_id,
        "title": title,
        "description": title,
        "section_type": "mixed",
        "status": "pending",
    }


def fact(fact_id, section_id, content="事实", url="https://real.example/source"):
    return {
        "id": fact_id,
        "content": content,
        "source_name": "IDC",
        "source_url": url,
        "credibility_score": 0.9,
        "related_sections": [section_id],
    }


class PipelineDeterminismTests(unittest.IsolatedAsyncioTestCase):
    def make_state(self, outline=None):
        state = STATE.create_initial_state("测试行业", "quality-test")
        state["outline"] = outline or []
        return state

    @staticmethod
    def make_writer():
        writer = WRITER.LeadWriter.__new__(WRITER.LeadWriter)
        writer.name = "LeadWriter"
        writer.logger = logging.getLogger("test.writer")
        writer.context_builder = PIPELINE.SectionContextBuilder()
        return writer

    @staticmethod
    def make_critic():
        critic = CRITIC.CriticMaster.__new__(CRITIC.CriticMaster)
        critic.name = "CriticMaster"
        critic.logger = logging.getLogger("test.critic")
        critic.context_builder = PIPELINE.SectionContextBuilder()
        return critic

    async def test_citation_url_is_only_from_canonical_evidence(self):
        current = section("s1", "市场规模")
        state = self.make_state([current])
        state["facts"] = [
            fact(
                "f1",
                "s1",
                "IDC 给出的市场规模",
                "https://real.example/idc",
            )
        ]
        writer = self.make_writer()

        async def fake_llm(**_kwargs):
            return json.dumps(
                {
                    "content": "规模结论 [[evidence:f1]]",
                    "used_evidence_ids": ["f1", "invented_fact"],
                    "citations": [
                        {
                            "source": "伪造来源",
                            "url": "https://evil.example/hallucinated",
                        }
                    ],
                    "key_points": [],
                },
                ensure_ascii=False,
            )

        writer.call_llm = fake_llm
        await writer._write_section(state, current)
        PIPELINE.assemble_report(state)

        self.assertIn("https://real.example/idc", state["final_report"])
        self.assertEqual(
            [reference["url"] for reference in state["references"]],
            ["https://real.example/idc"],
        )
        self.assertNotIn("evil.example", state["final_report"])
        self.assertEqual(
            state["section_provenance"]["s1"]["evidence_ids"], ["f1"]
        )

    def test_evidence_gap_never_falls_back_to_global_facts(self):
        state = self.make_state([section("s1", "有证据"), section("s2", "无证据")])
        state["facts"] = [fact("f1", "s1")]
        context = PIPELINE.SectionContextBuilder().build(
            state, state["outline"][1]
        )

        self.assertEqual(context.facts, [])
        self.assertEqual(context.evidence_ids, [])
        self.assertEqual(context.gaps[0]["section_id"], "s2")
        issues = []
        CRITIC.CriticMaster._inject_evidence_gap_issues(state, issues)
        routing = self.make_critic()._analyze_issues_for_routing(
            {"issues": [{**issues[0], "id": "issue_gap"}]}
        )
        self.assertTrue(routing["should_research"])
        state["facts"].append(fact("f2", "s2"))
        PIPELINE.SectionContextBuilder().build(state, state["outline"][1])
        self.assertEqual(state["evidence_gaps"][0]["status"], "RESOLVED")


    def test_sections_receive_distinct_fact_data_and_insight_contexts(self):
        state = self.make_state([section("s1", "A"), section("s2", "B")])
        state["facts"] = [fact("f1", "s1"), fact("f2", "s2")]
        state["data_points"] = [
            {
                "id": "dp1",
                "name": "A data",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
            },
            {
                "id": "dp2",
                "name": "B data",
                "related_sections": ["s2"],
                "input_evidence_ids": ["f2"],
            },
        ]
        state["insight_records"] = [
            {"id": "i1", "content": "A insight", "related_sections": ["s1"]},
            {"id": "i2", "content": "B insight", "related_sections": ["s2"]},
        ]
        builder = PIPELINE.SectionContextBuilder()
        first = builder.build(state, state["outline"][0])
        second = builder.build(state, state["outline"][1])

        self.assertEqual([item["id"] for item in first.facts], ["f1"])
        self.assertEqual([item["id"] for item in second.facts], ["f2"])
        self.assertEqual([item["id"] for item in first.data_points], ["dp1"])
        self.assertEqual([item["id"] for item in second.data_points], ["dp2"])
        self.assertEqual([item["id"] for item in first.insights], ["i1"])
        self.assertEqual([item["id"] for item in second.insights], ["i2"])

    def test_deterministic_assembly_preserves_section_numbers_exactly(self):
        state = self.make_state([section("s1", "市场规模")])
        state["draft_sections"] = {"s1": "市场规模为523亿元，增速18.7%。"}
        PIPELINE.assemble_report(state)
        self.assertIn("523亿元，增速18.7%", state["final_report"])
        self.assertEqual(
            state["draft_sections"]["s1"], "市场规模为523亿元，增速18.7%。"
        )

    async def test_critic_reviews_every_section_beyond_old_8000_boundary(self):
        state = self.make_state(
            [section("s1", "超长前章"), section("s2", "最后一章")]
        )
        state["draft_sections"] = {
            "s1": "正常内容。" * 3000,
            "s2": "这里包含严重错误-LAST。",
        }
        PIPELINE.assemble_report(state)
        state["phase"] = STATE.ResearchPhase.REVIEWING.value
        critic = self.make_critic()
        reviewed_prompts = []

        async def fake_llm(*, user_prompt, **_kwargs):
            reviewed_prompts.append(user_prompt)
            issue_list = []
            if "## 审核单元" in user_prompt and "严重错误-LAST" in user_prompt:
                issue_list = [
                    {
                        "target_section": "s2",
                        "issue_type": "hallucination",
                        "severity": "critical",
                        "location": "LAST",
                        "description": "最后一章严重错误",
                        "suggestion": "修正",
                        "requires_new_search": False,
                    }
                ]
            return json.dumps(
                {
                    "overall_assessment": {
                        "quality_score": 4 if issue_list else 9,
                        "verdict": "major_issues" if issue_list else "pass",
                        "summary": "review",
                    },
                    "issues": issue_list,
                },
                ensure_ascii=False,
            )

        critic.call_llm = fake_llm
        result = await critic._review_content(state)
        self.assertIn("s2", state["review_coverage"]["reviewed_units"])
        self.assertTrue(state["review_coverage"]["complete"])
        self.assertTrue(
            any(issue.get("target_section") == "s2" for issue in result["issues"])
        )
        self.assertTrue(any("严重错误-LAST" in prompt for prompt in reviewed_prompts))

    async def test_targeted_revision_changes_only_target_section(self):
        state = self.make_state(
            [section("s1", "一"), section("s2", "二"), section("s3", "三")]
        )
        state["draft_sections"] = {
            "s1": "section one unchanged",
            "s2": "section two unchanged",
            "s3": "section three old",
        }
        state["facts"] = [fact("f3", "s3", "修订证据")]
        state["section_provenance"] = {
            "s1": {"evidence_ids": []},
            "s2": {"evidence_ids": []},
            "s3": {"evidence_ids": ["f3"]},
        }
        state["critic_feedback"] = [
            {
                "id": "issue_s3",
                "target_section": "s3",
                "issue_type": "logic_error",
                "severity": "major",
                "description": "修订第三章",
                "suggestion": "局部修订",
                "status": "OPEN",
                "resolved": False,
                "history": [],
            }
        ]
        state["phase"] = STATE.ResearchPhase.REVISING.value
        writer = self.make_writer()
        prompts = []

        async def fake_llm(*, user_prompt, **_kwargs):
            prompts.append(user_prompt)
            if "目标章节" in user_prompt:
                return json.dumps(
                    {
                        "revised_content": "section three revised [[evidence:f3]]",
                        "used_evidence_ids": ["f3"],
                        "addressed_issue_ids": ["issue_s3"],
                    }
                )
            return json.dumps({})

        writer.call_llm = fake_llm
        await writer._revise_report(state)

        self.assertEqual(state["draft_sections"]["s1"], "section one unchanged")
        self.assertEqual(state["draft_sections"]["s2"], "section two unchanged")
        self.assertIn("section three revised", state["draft_sections"]["s3"])
        self.assertEqual(state["critic_feedback"][0]["status"], "ADDRESSED")
        self.assertTrue(
            all("section one unchanged" not in prompt for prompt in prompts if "目标章节" in prompt)
        )

    def test_issue_lifecycle_reuses_id_and_critic_resolves(self):
        state = self.make_state([section("s3", "三")])
        critic = self.make_critic()
        raw = {
            "target_section": "s3",
            "issue_type": "logic_error",
            "severity": "major",
            "location": "第二段",
            "description": "推理跳步",
            "suggestion": "补足逻辑",
            "requires_new_search": False,
        }
        first = critic._merge_issue_lifecycle(state, [raw])[0]
        issue_id = first["id"]
        PIPELINE.transition_issue(first, "ADDRESSED", "LeadWriter")
        second = critic._merge_issue_lifecycle(state, [raw])[0]
        self.assertEqual(second["id"], issue_id)
        self.assertEqual(len(state["critic_feedback"]), 1)
        self.assertEqual(second["status"], "OPEN")

        PIPELINE.transition_issue(second, "ADDRESSED", "LeadWriter")
        state["review_coverage"] = {"reviewed_units": ["s3"]}
        critic._merge_issue_lifecycle(state, [])
        self.assertEqual(second["status"], "RESOLVED")
        self.assertIn(
            "VERIFIED", [event["to"] for event in second["history"]]
        )

    def test_single_critical_explicit_search_always_routes_to_research(self):
        critic = self.make_critic()
        result = critic._analyze_issues_for_routing(
            {
                "issues": [
                    {
                        "id": "issue_critical",
                        "target_section": "s1",
                        "issue_type": "hallucination",
                        "severity": "critical",
                        "requires_new_search": True,
                        "search_query": "authoritative market size",
                    },
                    {
                        "id": "issue_minor",
                        "severity": "minor",
                        "requires_new_search": False,
                    },
                ]
            }
        )
        self.assertTrue(result["should_research"])
        self.assertEqual(
            result["search_requests"][0]["issue_id"], "issue_critical"
        )

    async def test_supplementary_evidence_traces_issue_iteration_and_source(self):
        state = self.make_state([section("s3", "第三章")])
        state["phase"] = STATE.ResearchPhase.RE_RESEARCHING.value
        state["iteration"] = 2
        state["hypotheses"] = [
            {
                "id": "h_1",
                "content": "新增事实支持假设",
                "status": "unverified",
                "evidence_for": ["legacy summary retained for display only"],
                "evidence_against": [],
            }
        ]
        state["pending_search_requests"] = [
            {
                "query": "target query",
                "issue_id": "issue_gap",
                "trigger_issue_ids": ["issue_gap"],
                "target_section": "s3",
                "severity": "critical",
            }
        ]
        scout = SCOUT.DeepScout.__new__(SCOUT.DeepScout)
        scout.name = "DeepScout"
        scout.logger = logging.getLogger("test.scout")
        scout.fact_fingerprints = {}

        async def fake_search(_query, count=8):
            return [
                {
                    "url": "https://real.example/new",
                    "site_name": "Official",
                    "title": "Real source",
                    "date": "2026-08-01",
                    "author": "Official Author",
                    "doi": "10.1234/example.7",
                }
            ]

        async def fake_analysis(_topic, _query, _results, _hypotheses=None):
            return {
                "extracted_facts": [
                    {
                        "content": "新增事实",
                        "source_result_index": 1,
                        "source_url": "https://evil.example/invented",
                        "source_name": "Invented",
                        "source_type": "official",
                        "credibility_score": 0.01,
                        "credibility_features": {
                            "is_primary_source": True,
                            "claim_is_directly_attributed": True,
                        },
                        "related_hypothesis": "h_1",
                        "evidence_assessment": {
                            "stance": "supports",
                            "strength": "MODERATE",
                            "evidence_span": "新增事实",
                            "reason": "直接关联但只覆盖假设的一部分",
                        },
                    }
                ]
            }

        scout._execute_search = fake_search
        scout._analyze_supplementary_results = fake_analysis
        await scout._supplementary_research(state)
        added = state["facts"][0]
        self.assertEqual(added["source_url"], "https://real.example/new")
        self.assertEqual(added["iteration"], 2)
        self.assertEqual(added["trigger_issue_ids"], ["issue_gap"])
        self.assertEqual(added["related_sections"], ["s3"])
        self.assertEqual(state["new_evidence_ids"], [added["id"]])
        self.assertNotEqual(added["credibility_score"], 0.01)
        self.assertIn("credibility_features", added)
        self.assertIn("canonical_source_id", added["metadata"])
        self.assertTrue(added["credibility_features"]["has_publication_date"])
        self.assertTrue(added["credibility_features"]["has_author_metadata"])
        self.assertTrue(added["credibility_features"]["has_doi"])
        self.assertEqual(added["metadata"]["date"], "2026-08-01")
        self.assertEqual(added["metadata"]["author"], "Official Author")
        self.assertEqual(added["metadata"]["doi"], "10.1234/example.7")
        self.assertEqual(added["related_hypothesis"], "h_1")
        self.assertEqual(added["hypothesis_stance"], "supports")
        self.assertEqual(added["evidence_strength"], "MODERATE")
        self.assertEqual(added["evidence_span"], "新增事实")
        self.assertEqual(state["hypotheses"][0]["supporting_fact_ids"], [added["id"]])
        self.assertEqual(state["hypotheses"][0]["status"], "unverified")
        self.assertEqual(
            state["hypotheses"][0]["evidence_for"],
            ["legacy summary retained for display only"],
        )

    def test_dead_final_check_is_removed(self):
        self.assertFalse(hasattr(CRITIC.CriticMaster, "final_check"))
        self.assertFalse(hasattr(CRITIC.CriticMaster, "FINAL_CHECK_PROMPT"))


if __name__ == "__main__":
    unittest.main()
