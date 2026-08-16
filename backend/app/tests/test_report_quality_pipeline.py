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

    async def test_initial_section_with_novel_number_degrades_to_validation_gap(self):
        current = section("s1", "市场规模")
        state = self.make_state([current])
        state["facts"] = [fact("f1", "s1", "市场需求持续增长")]
        writer = self.make_writer()

        async def fake_llm(**_kwargs):
            return json.dumps(
                {
                    "content": "市场规模达到999亿元 [[evidence:f1]]",
                    "key_points": ["市场规模达到999亿元"],
                    "section_summary": "市场规模达到999亿元",
                },
                ensure_ascii=False,
            )

        writer.call_llm = fake_llm
        await writer._write_section(state, current)

        self.assertNotIn("999", state["draft_sections"]["s1"])
        self.assertIn("数值表述", state["draft_sections"]["s1"])
        self.assertEqual(state["section_provenance"]["s1"]["evidence_ids"], [])
        self.assertTrue(
            any(
                gap.get("missing")
                == "Generated prose failed scoped numeric evidence validation"
                for gap in state["evidence_gaps"]
            )
        )

    async def test_targeted_rewrite_with_novel_number_preserves_original_bytes(self):
        current = section("s1", "市场规模")
        state = self.make_state([current])
        original = "原始章节逐字保留 [[evidence:f1]]\n"
        original_provenance = {
            "evidence_ids": ["f1"],
            "source_ids": ["source_existing"],
            "content_sha256": "unchanged",
        }
        state["facts"] = [fact("f1", "s1", "市场需求持续增长")]
        state["draft_sections"] = {"s1": original}
        state["section_provenance"] = {"s1": dict(original_provenance)}
        state["critic_feedback"] = [
            {
                "id": "issue_numeric",
                "target_section": "s1",
                "issue_type": "logic_error",
                "severity": "major",
                "description": "局部修订",
                "suggestion": "补强表述",
                "status": "OPEN",
                "history": [],
            }
        ]
        state["phase"] = STATE.ResearchPhase.REVISING.value
        writer = self.make_writer()

        async def fake_llm(*, user_prompt, **_kwargs):
            if "## 目标章节" in user_prompt:
                return json.dumps(
                    {
                        "revised_content": "市场规模达到999亿元 [[evidence:f1]]",
                        "key_points": ["达到999亿元"],
                        "section_summary": "达到999亿元",
                        "addressed_issue_ids": ["issue_numeric"],
                    },
                    ensure_ascii=False,
                )
            return json.dumps({})

        writer.call_llm = fake_llm
        await writer._revise_report(state)

        self.assertEqual(state["draft_sections"]["s1"], original)
        self.assertEqual(state["section_provenance"]["s1"], original_provenance)
        self.assertEqual(state["critic_feedback"][0]["status"], "OPEN")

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

    def test_critic_sees_only_used_and_citation_resolvable_evidence(self):
        state = self.make_state([section("s1", "证据范围")])
        state["facts"] = [
            fact("f_used", "s1", "正文实际引用"),
            fact("f_unused", "s1", "同章但未引用"),
            fact("f_unresolved", "s1", "没有来源", url=""),
        ]
        critic = self.make_critic()

        evidence = critic._evidence_for_unit(
            state,
            {
                "id": "s1",
                "section": state["outline"][0],
                "evidence_ids": ["f_used", "f_unresolved"],
            },
        )

        self.assertEqual([item["id"] for item in evidence], ["f_used"])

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
            },
            {
                "id": "issue_global",
                "target_section": "global",
                "issue_type": "bias",
                "severity": "minor",
                "description": "全局问题不能由第三章代答",
                "suggestion": "等待全局复核",
                "status": "OPEN",
                "resolved": False,
                "history": [],
            },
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
                        "addressed_issue_ids": ["issue_s3", "issue_global"],
                    }
                )
            return json.dumps({})

        writer.call_llm = fake_llm
        await writer._revise_report(state)

        self.assertEqual(state["draft_sections"]["s1"], "section one unchanged")
        self.assertEqual(state["draft_sections"]["s2"], "section two unchanged")
        self.assertIn("section three revised", state["draft_sections"]["s3"])
        self.assertEqual(state["critic_feedback"][0]["status"], "ADDRESSED")
        self.assertEqual(state["critic_feedback"][1]["status"], "OPEN")
        self.assertTrue(
            all("section one unchanged" not in prompt for prompt in prompts if "目标章节" in prompt)
        )

    async def test_hypothesis_change_without_plan_links_only_rewrites_fact_section(self):
        state = self.make_state([section("s1", "假设章"), section("s2", "旁章")])
        state["facts"] = [
            {
                **fact("f1", "s1", "假设检验证据"),
                "related_hypothesis": "h1",
                "hypothesis_stance": "supports",
            },
            fact("f2", "s2", "旁章证据"),
        ]
        state["hypotheses"] = [
            {
                "id": "h1",
                "content": "路线已经收敛",
                "status": "supported",
                "supporting_fact_ids": ["f1"],
                "refuting_fact_ids": [],
            }
        ]
        state["draft_sections"] = {
            "s1": "现有证据支持路线收敛 [[evidence:f1]]",
            "s2": "旁章逐字保持 [[evidence:f2]]",
        }
        state["section_provenance"] = {
            "s1": {"evidence_ids": ["f1"], "content_sha256": "old-s1"},
            "s2": {"evidence_ids": ["f2"], "content_sha256": "old-s2"},
        }
        writer = self.make_writer()
        await writer._pipeline()._prepare_plan(state, call_model=False)
        self.assertEqual(
            state["report_plan"]["hypothesis_synthesis"][0]["status"],
            "SUPPORTED",
        )
        plan_without_hypothesis_links = json.loads(
            json.dumps(state["report_plan"], ensure_ascii=False)
        )
        for planned_section in plan_without_hypothesis_links["sections"]:
            for claim in planned_section.get("planned_claims", []):
                claim["hypothesis_ids"] = []
        state["report_plan"] = plan_without_hypothesis_links
        self.assertFalse(
            any(
                claim.get("hypothesis_ids")
                for planned_section in state["report_plan"]["sections"]
                for claim in planned_section.get("planned_claims", [])
            )
        )
        untouched_provenance = dict(state["section_provenance"]["s2"])
        state["hypotheses"][0].update(
            {
                "status": "refuted",
                "supporting_fact_ids": [],
                "refuting_fact_ids": ["f1"],
            }
        )
        state["facts"][0]["hypothesis_stance"] = "refutes"
        state["phase"] = STATE.ResearchPhase.REVISING.value
        rewrite_prompts = []

        async def fake_llm(*, user_prompt, **_kwargs):
            if user_prompt.startswith("Build one JSON report_plan"):
                return json.dumps(
                    plan_without_hypothesis_links,
                    ensure_ascii=False,
                )
            if "## 目标章节" in user_prompt:
                rewrite_prompts.append(user_prompt)
                return json.dumps(
                    {
                        "revised_content": (
                            "现有证据并不支持路线已经收敛 "
                            "[[evidence:f1]]"
                        ),
                        "key_points": [],
                        "addressed_issue_ids": [],
                    },
                    ensure_ascii=False,
                )
            return json.dumps({})

        writer.call_llm = fake_llm
        await writer._revise_report(state)

        self.assertEqual(len(rewrite_prompts), 1, rewrite_prompts)
        self.assertIn("目标章节", rewrite_prompts[0])
        self.assertIn("并不支持", state["draft_sections"]["s1"])
        self.assertEqual(state["draft_sections"]["s2"], "旁章逐字保持 [[evidence:f2]]")
        self.assertEqual(state["section_provenance"]["s2"], untouched_provenance)
        self.assertEqual(
            state["report_plan"]["hypothesis_synthesis"][0]["status"],
            "REFUTED",
        )
        self.assertIn(
            "hypothesis_outcome_changed",
            state["report_composition_metadata"]["plan_refresh_reasons"],
        )
        self.assertFalse(
            any(
                claim.get("hypothesis_ids")
                for planned_section in state["report_plan"]["sections"]
                for claim in planned_section.get("planned_claims", [])
            )
        )

    def test_hypothesis_fact_ids_route_through_section_evidence_scope(self):
        state = self.make_state([section("s1", "假设章"), section("s2", "旁章")])
        state["facts"] = [fact("f1", "s1"), fact("f2", "s2")]
        state["hypotheses"] = [
            {
                "id": "h1",
                "status": "refuted",
                "supporting_fact_ids": [],
                "refuting_fact_ids": ["f1"],
            }
        ]
        sections = [
            {
                "section_id": "s1",
                "planned_claims": [
                    {
                        "claim_id": "c1",
                        "evidence_ids": ["f1"],
                        "hypothesis_ids": [],
                    }
                ],
            },
            {
                "section_id": "s2",
                "planned_claims": [
                    {
                        "claim_id": "c2",
                        "evidence_ids": ["f2"],
                        "hypothesis_ids": [],
                    }
                ],
            },
        ]
        old_plan = {
            "hypothesis_synthesis": [
                {
                    "hypothesis_id": "h1",
                    "status": "SUPPORTED",
                    "evidence_ids": [],
                }
            ],
            "sections": sections,
        }
        new_plan = {
            "hypothesis_synthesis": [
                {
                    "hypothesis_id": "h1",
                    "status": "REFUTED",
                    "evidence_ids": [],
                }
            ],
            "sections": sections,
        }

        targets = self.make_writer()._pipeline()._changed_hypothesis_sections(
            state, old_plan, new_plan
        )

        self.assertEqual(targets, ["s1"])
        self.assertEqual(json.loads(json.dumps(targets)), ["s1"])

    async def test_evidence_less_hallucination_is_replaced_by_gap(self):
        state = self.make_state([section("s1", "无证据章")])
        state["draft_sections"] = {"s1": "没有依据的确定性结论"}
        state["section_provenance"] = {"s1": {"evidence_ids": []}}
        state["critic_feedback"] = [
            {
                "id": "issue_hallucination",
                "target_section": "s1",
                "issue_type": "hallucination",
                "severity": "major",
                "description": "删除无证据结论",
                "suggestion": "明确证据缺口",
                "status": "OPEN",
                "history": [],
            }
        ]
        state["phase"] = STATE.ResearchPhase.REVISING.value
        writer = self.make_writer()
        writer.call_llm = lambda **_kwargs: None

        async def empty_llm(**_kwargs):
            return json.dumps({})

        writer.call_llm = empty_llm
        await writer._revise_report(state)

        self.assertNotIn("确定性结论", state["draft_sections"]["s1"])
        self.assertIn("未检索到", state["draft_sections"]["s1"])
        self.assertEqual(
            state["critic_feedback"][0]["status"], "ADDRESSED"
        )

    async def test_cancellation_during_components_does_not_publish(self):
        state = self.make_state([section("s1", "取消测试")])
        state["facts"] = [fact("f1", "s1")]
        state["phase"] = STATE.ResearchPhase.WRITING.value
        writer = self.make_writer()

        async def fake_llm(*, user_prompt, **_kwargs):
            if "## 最终章节正文" in user_prompt:
                state["cancelled"] = True
                return json.dumps(
                    {"executive_summary": {"content": "不应发布"}}
                )
            if "## 章节为什么存在" in user_prompt:
                return json.dumps(
                    {"content": "正文 [[evidence:f1]]", "key_points": []}
                )
            return json.dumps({})

        writer.call_llm = fake_llm
        await writer._write_report(state)

        self.assertTrue(state["cancelled"])
        self.assertEqual(state["phase"], STATE.ResearchPhase.WRITING.value)
        self.assertFalse(state.get("final_report"))
        self.assertFalse(
            any(
                event_type == "report_draft"
                for event_type, _ in state.get("_test_messages", [])
            )
        )

    async def test_component_array_schema_falls_back_without_crash(self):
        state = self.make_state([section("s1", "组件")])
        state["facts"] = [fact("f1", "s1")]
        state["draft_sections"] = {"s1": "正文 [[evidence:f1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}
        writer = self.make_writer()

        async def array_llm(**_kwargs):
            return json.dumps([{"unexpected": "array"}])

        writer.call_llm = array_llm
        await writer._generate_report_components(state)

        self.assertEqual(state["report_components"], {})

    async def test_final_components_cannot_introduce_novel_numbers(self):
        state = self.make_state([section("s1", "组件数值")])
        state["facts"] = [
            fact("f1", "s1", "截至2025年，证据支持谨慎判断")
        ]
        state["draft_sections"] = {"s1": "正文 [[evidence:f1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}
        writer = self.make_writer()

        async def component_llm(**_kwargs):
            return json.dumps(
                {
                    "executive_summary": {
                        "content": "市场规模达到999亿元 [[evidence:f1]]"
                    },
                    "conclusions": {
                        "items": ["截至2025年仍需谨慎 [[evidence:f1]]"]
                    },
                    "outlook": {"content": "未来增长999% [[evidence:f1]]"},
                },
                ensure_ascii=False,
            )

        writer.call_llm = component_llm
        await writer._generate_report_components(state)

        self.assertNotIn("executive_summary", state["report_components"])
        self.assertNotIn("outlook", state["report_components"])
        self.assertEqual(
            state["report_components"]["conclusions"]["items"],
            ["截至2025年仍需谨慎 [[evidence:f1]]"],
        )

    def test_global_new_hypothesis_fact_routes_only_to_planned_section(self):
        state = self.make_state([section("s1", "假设"), section("s2", "旁章")])
        state["new_evidence_ids"] = ["f_new", "f_other"]
        state["facts"] = [
            {
                **fact("f_new", "s1"),
                "related_sections": [],
                "related_hypothesis": "h1",
            },
            {
                **fact("f_other", "s2"),
                "related_sections": [],
                "related_hypothesis": "h2",
            },
        ]
        plan = {
            "sections": [
                {
                    "section_id": "s1",
                    "planned_claims": [
                        {"claim_id": "c1", "hypothesis_ids": ["h1"]}
                    ],
                },
                {"section_id": "s2", "planned_claims": []},
            ]
        }

        self.make_writer()._pipeline()._route_new_hypothesis_evidence(
            state, plan
        )

        self.assertEqual(state["facts"][0]["related_sections"], ["s1"])
        self.assertEqual(state["facts"][1]["related_sections"], [])

    def test_critic_flags_only_approved_missing_or_unexplained_figures(self):
        state = self.make_state([section("s1", "图表")])
        state["report_plan"] = {
            "sections": [
                {
                    "section_id": "s1",
                    "planned_claims": [],
                    "figure_ids": ["c1", "ineligible"],
                }
            ]
        }
        state["figure_manifest"] = [
            {
                "chart_id": "c1",
                "section_id": "s1",
                "eligible_for_report": True,
            }
        ]
        state["draft_sections"] = {"s1": "图表章节尚未插图"}
        issues = []
        CRITIC.CriticMaster._inject_writer_v2_artifact_issues(state, issues)
        self.assertEqual([item["location"] for item in issues], ["figure:c1"])
        self.assertFalse(issues[0]["requires_new_search"])

        state["draft_sections"]["s1"] = "[[chart:c1]]"
        issues = []
        CRITIC.CriticMaster._inject_writer_v2_artifact_issues(state, issues)
        self.assertEqual([item["location"] for item in issues], ["figure:c1"])
        self.assertIn("lacks nearby", issues[0]["description"])

        state["draft_sections"]["s1"] = (
            "该图汇总了本节允许证据所呈现的变化方向。\n\n"
            "[[chart:c1]]\n\n"
            "图中差异说明趋势并非装饰，而是支撑本节判断的结构性信号。"
        )
        issues = []
        CRITIC.CriticMaster._inject_writer_v2_artifact_issues(state, issues)
        self.assertEqual(issues, [])

        # The shared chart marker contract: a marker buried in a code fence
        # is not a figure placement, so the critic still reports it missing.
        state["draft_sections"]["s1"] = "```text\n[[chart:c1]]\n```"
        issues = []
        CRITIC.CriticMaster._inject_writer_v2_artifact_issues(state, issues)
        self.assertEqual([item["location"] for item in issues], ["figure:c1"])
        self.assertIn("missing", issues[0]["description"])

    def test_provenance_uses_shared_standalone_chart_marker_contract(self):
        state = self.make_state([section("s1", "图表")])
        state["figure_manifest"] = [
            {
                "chart_id": "c1",
                "section_id": "s1",
                "eligible_for_report": True,
                "input_evidence_ids": ["f1"],
            }
        ]
        # Fenced and inline occurrences are not recognized placements.
        state["draft_sections"] = {"s1": "```text\n[[chart:c1]]\n```\n行内 [[chart:c1]]"}
        self.assertEqual(PIPELINE.collect_provenance_evidence_ids(state), [])
        # A standalone marker line collects the figure's evidence lineage.
        state["draft_sections"] = {"s1": "分析文字\n\n[[chart:c1]]"}
        self.assertEqual(
            PIPELINE.collect_provenance_evidence_ids(state), ["f1"]
        )

    def test_render_chart_markers_respects_standalone_contract(self):
        state = self.make_state([section("s1", "图表")])
        state["figure_manifest"] = [
            {
                "chart_id": "c1",
                "section_id": "s1",
                "eligible_for_report": True,
            }
        ]
        content = (
            "[[chart:c1]]\n\n"
            "```text\n[[chart:c1]]\n```\n\n"
            "行内 [[chart:c1]] 与 `[[chart:c1]]`\n\n"
            "    [[chart:c1]]\n\n"
            "[[chart:_bad]]\n"
        )
        seen: set = set()
        rendered = PIPELINE.render_chart_markers(content, state, "s1", seen)
        # Only the first standalone line is a recognized placement; the
        # fenced, inline, indented, and bad-ID occurrences stay literal.
        self.assertEqual(seen, {"c1"})
        self.assertEqual(rendered.count("[[chart:c1]]"), 5)
        self.assertIn("    [[chart:c1]]", rendered)
        self.assertIn("[[chart:_bad]]", rendered)

        # A subsequent standalone placement is a duplicate, while a fenced
        # occurrence never consumes the seen budget.
        again = PIPELINE.render_chart_markers(
            "```text\n[[chart:c1]]\n```\n\n[[chart:c1]]",
            state,
            "s1",
            seen,
        )
        self.assertIn("[duplicate chart omitted: c1]", again)
        self.assertIn("```text\n[[chart:c1]]\n```", again)

    def test_legacy_components_are_validated_during_composition(self):
        state = self.make_state([section("s1", "正文")])
        state["facts"] = [fact("f1", "s1")]
        state["draft_sections"] = {"s1": "正文 [[evidence:f1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}
        state["report_components"] = {
            "executive_summary": {
                "content": (
                    "摘要 [[evidence:f1]] [[evidence:ghost]] "
                    "[[chart:ghost]] <img src=x onerror=alert(1)> "
                    "[恶意](javascript:alert(1))"
                ),
                "evidence_ids": ["f1"],
            },
            "conclusions": {
                "items": ["结论 [[evidence:ghost]]"],
                "evidence_ids": [],
            },
        }

        PIPELINE.assemble_report(state)

        self.assertIn("https://real.example/source", state["final_report"])
        self.assertNotIn("[[evidence:ghost]]", state["final_report"])
        self.assertNotIn("[[chart:ghost]]", state["final_report"])
        self.assertNotIn("<img", state["final_report"])
        self.assertNotIn("javascript:", state["final_report"])

    def test_derived_artifact_cannot_cite_its_own_url(self):
        state = self.make_state([section("s1", "派生分析")])
        state["facts"] = [fact("f1", "s1", url="https://real.example/f1")]
        state["derived_artifacts"] = [
            {
                "id": "d1",
                "output": "计算输出",
                "source_url": "https://invented.example/derived",
                "input_evidence_ids": ["f1"],
                "related_sections": ["s1"],
                "eligible_for_report": True,
            }
        ]
        resolver = PIPELINE.CitationResolver(state)

        rendered = resolver.render_markers("结果 [[evidence:d1]]", ["d1"])

        self.assertIn("https://real.example/f1", rendered)
        self.assertNotIn("invented.example", rendered)

    def test_analysis_products_only_inherit_canonical_fact_sources(self):
        state = self.make_state([section("s1", "分析")])
        state["facts"] = [fact("f1", "s1", url="https://real.example/f1")]
        products = {
            "data_points": "dp1",
            "time_series": "ts1",
            "distributions": "dist1",
            "insight_records": "i1",
            "derived_artifacts": "d1",
        }
        for field, item_id in products.items():
            state[field] = [
                {
                    "id": item_id,
                    "source_url": f"https://invented.example/{item_id}",
                    "input_evidence_ids": ["f1"],
                    "related_sections": ["s1"],
                    "eligible_for_report": True,
                }
            ]
        resolver = PIPELINE.CitationResolver(state)

        for item_id in products.values():
            rendered = resolver.render_markers(
                f"结果 [[evidence:{item_id}]]", [item_id]
            )
            self.assertIn("https://real.example/f1", rendered)
            self.assertNotIn("invented.example", rendered)

        # A later analysis collection cannot shadow a fact by reusing its ID.
        state["data_points"].append(
            {"id": "f1", "source_url": "https://invented.example/shadow"}
        )
        shadow_safe = PIPELINE.CitationResolver(state).render_markers(
            "事实 [[evidence:f1]]", ["f1"]
        )
        self.assertIn("https://real.example/f1", shadow_safe)
        self.assertNotIn("invented.example", shadow_safe)

    def test_non_fact_artifact_with_colliding_id_never_inherits_fact_authority(self):
        state = self.make_state([section("s1", "碰撞")])
        state["facts"] = [fact("f1", "s1", url="https://real.example/f1")]
        state["data_points"] = [
            {
                "id": "f1",  # Reuses the canonical fact ID in another collection.
                "name": "分析产物",
                "value": 88,
                "related_sections": ["s1"],
                "input_evidence_ids": [],
            }
        ]
        resolver = PIPELINE.CitationResolver(state)

        # Identity / collection provenance, not the ID string, grants direct
        # fact authority. The colliding artifact has no lineage and therefore
        # no sources at all.
        self.assertEqual(
            resolver.sources_for_evidence(state["data_points"][0]), []
        )
        self.assertIsNone(resolver.source_for_evidence(state["data_points"][0]))
        # Canonical first-occurrence-wins ID resolution is preserved.
        rendered = resolver.render_markers("事实 [[evidence:f1]]", ["f1"])
        self.assertIn("https://real.example/f1", rendered)

    def test_colliding_id_artifact_inherits_only_its_own_lineage(self):
        state = self.make_state([section("s1", "碰撞")])
        state["facts"] = [
            fact("f1", "s1", url="https://real.example/f1"),
            fact("f2", "s1", url="https://real.example/f2"),
        ]
        state["data_points"] = [
            {
                "id": "f1",  # Collides with fact f1, but lineage points at f2.
                "name": "分析产物",
                "value": 88,
                "related_sections": ["s1"],
                "input_evidence_ids": ["f2"],
            }
        ]
        resolver = PIPELINE.CitationResolver(state)
        sources = resolver.sources_for_evidence(state["data_points"][0])
        self.assertEqual(
            [source["url"] for source in sources],
            ["https://real.example/f2"],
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
