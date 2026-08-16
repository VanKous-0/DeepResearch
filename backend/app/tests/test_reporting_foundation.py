"""Focused authority and determinism tests for the Writer V2 foundation."""

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "reporting_foundation_test_pkg"


def load_modules():
    root_package = types.ModuleType(PACKAGE)
    root_package.__path__ = [str(ROOT)]
    sys.modules[PACKAGE] = root_package

    loaded = {}
    for name, filename in (
        ("state", "state.py"),
        ("transition_layer", "transition_layer.py"),
        ("quality_pipeline", "quality_pipeline.py"),
    ):
        spec = importlib.util.spec_from_file_location(
            f"{PACKAGE}.{name}", ROOT / filename
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[name] = module

    reporting_root = ROOT / "reporting"
    reporting_package = types.ModuleType(f"{PACKAGE}.reporting")
    reporting_package.__path__ = [str(reporting_root)]
    sys.modules[reporting_package.__name__] = reporting_package
    for name in (
        "models",
        "validators",
        "figure_binding",
        "synthesis",
        "narrative_planner",
        "section_packet",
        "global_editor",
        "composer",
        "section_writer",
    ):
        spec = importlib.util.spec_from_file_location(
            f"{PACKAGE}.reporting.{name}", reporting_root / f"{name}.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        loaded[name] = module
    return loaded


MODULES = load_modules()
STATE = MODULES["state"]
MODELS = MODULES["models"]
VALIDATORS = MODULES["validators"]
FIGURES = MODULES["figure_binding"]
SYNTHESIS = MODULES["synthesis"]
PLANNER = MODULES["narrative_planner"]
PACKETS = MODULES["section_packet"]
EDITOR = MODULES["global_editor"]
COMPOSER = MODULES["composer"]
SECTION_WRITER = MODULES["section_writer"]


def section(section_id, title):
    return {
        "id": section_id,
        "title": title,
        "description": f"分析{title}",
        "section_type": "mixed",
        "status": "pending",
        "requires_chart": section_id == "s1",
    }


def fact(fact_id, section_id, content):
    return {
        "id": fact_id,
        "content": content,
        "source_name": "Official",
        "source_url": f"https://real.example/{fact_id}",
        "credibility_score": 0.9,
        "related_sections": [section_id],
    }


class ReportingFoundationTests(unittest.TestCase):
    def make_state(self):
        state = STATE.create_initial_state("测试产业发展", "reporting-foundation")
        state["outline"] = [section("s1", "市场"), section("s2", "竞争")]
        first = fact("f1", "s1", "市场需求持续增长")
        first.update(
            {
                "related_hypothesis": "h1",
                "hypothesis_stance": "supports",
                "evidence_strength": "STRONG",
            }
        )
        state["facts"] = [first, fact("f2", "s2", "竞争格局仍然分散")]
        state["data_points"] = [
            {
                "id": "dp1",
                "name": "需求指数",
                "value": 88,
                "unit": "点",
                "source": "Official",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
            }
        ]
        state["time_series"] = [
            {
                "id": "ts1",
                "metric": "需求指数",
                "unit": "点",
                "data": [{"year": 2025, "value": 88}],
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
            }
        ]
        state["insight_records"] = [
            {
                "id": "i1",
                "content": "需求是当前扩张的主要信号",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
            }
        ]
        state["derived_artifacts"] = [
            {
                "id": "d1",
                "artifact_type": "quantitative_analysis_output",
                "output": "趋势计算与原始数据一致",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
                "execution_success": True,
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        ]
        state["hypotheses"] = [
            {
                "id": "h1",
                "content": "需求会推动市场扩张",
                "status": "supported",
                "support_score": 1.4,
                "refute_score": 0.0,
                "supporting_fact_ids": ["f1"],
                "refuting_fact_ids": [],
                "independent_support_sources": 2,
                "independent_refute_sources": 0,
            }
        ]
        state["charts"] = [
            {
                "id": "c1",
                "title": "需求趋势",
                "type": "line",
                "section_id": "s2",  # Deliberately conflicts with lineage.
                "input_evidence_ids": ["ts1"],
                "echarts_option": {
                    "xAxis": {"data": [2025]},
                    "series": [{"type": "line", "data": [88]}],
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            },
            {
                "id": "c_no_lineage",
                "title": "无来源图",
                "type": "bar",
                "echarts_option": {"series": [{"type": "bar", "data": [1]}]},
                "eligible_for_report": False,
            },
            {
                "id": "c_no_render",
                "title": "不可渲染图",
                "type": "line",
                "input_evidence_ids": ["f1"],
            },
        ]
        return state

    def test_json_safe_helpers_reject_runtime_objects(self):
        self.assertEqual(MODELS.json_safe_copy({"a": (1, 2)}), {"a": [1, 2]})
        with self.assertRaises(TypeError):
            MODELS.json_safe_copy({"bad": {"set"}})

    def test_synthesis_and_invalid_json_fallback_close_hypothesis_and_chart(self):
        state = self.make_state()
        synthesis = SYNTHESIS.build_research_synthesis(state)
        plan = PLANNER.NarrativePlanner.resolve("{not json", synthesis)

        self.assertEqual(plan["planning_mode"], "fallback")
        self.assertEqual(
            [item["section_id"] for item in plan["sections"]], ["s1", "s2"]
        )
        first_claims = plan["sections"][0]["planned_claims"]
        hypothesis_claim = next(
            item for item in first_claims if item["evidence_ids"] == ["f1"]
        )
        self.assertEqual(hypothesis_claim["hypothesis_ids"], ["h1"])
        self.assertNotIn("h1", hypothesis_claim["evidence_ids"])
        self.assertEqual(plan["sections"][0]["figure_ids"], ["c1"])
        self.assertEqual(plan["sections"][1]["figure_ids"], [])

    def test_planner_removes_unknown_and_cross_section_ids(self):
        synthesis = SYNTHESIS.build_research_synthesis(self.make_state())
        raw = {
            "thesis": "证据支持的研究主线",
            "sections": [
                {"section_id": "ghost", "planned_claims": []},
                {
                    "section_id": "s1",
                    "purpose": "解释市场驱动因素",
                    "planned_claims": [
                        {
                            "claim": "市场需求持续增长",
                            "evidence_ids": ["f1", "f2", "h1", "fake"],
                            "hypothesis_ids": ["h1", "ghost_h"],
                        },
                        {
                            "claim": "市场规模达到999亿元",
                            "evidence_ids": ["f1"],
                            "hypothesis_ids": [],
                        },
                        {
                            "claim": "市场规模达到0.9亿元",
                            "evidence_ids": ["f1"],
                            "hypothesis_ids": [],
                        },
                    ],
                    "figure_ids": ["c1", "fake_chart"],
                },
                {
                    "section_id": "s2",
                    "planned_claims": [
                        {
                            "claim": "竞争格局仍然分散",
                            "evidence_ids": ["f2"],
                            "hypothesis_ids": ["h1"],
                        }
                    ],
                    "figure_ids": [
                        "c1",
                        "c_no_lineage",
                        "c_no_render",
                    ],
                },
            ],
        }
        plan = PLANNER.NarrativePlanner.resolve(raw, synthesis)
        claim = plan["sections"][0]["planned_claims"][0]

        self.assertEqual(claim["evidence_ids"], ["f1"])
        self.assertEqual(claim["hypothesis_ids"], ["h1"])
        self.assertEqual(len(plan["sections"][0]["planned_claims"]), 1)
        self.assertEqual(plan["sections"][0]["figure_ids"], ["c1"])
        self.assertEqual(
            plan["sections"][1]["planned_claims"][0]["hypothesis_ids"], []
        )
        self.assertEqual(plan["sections"][1]["figure_ids"], [])
        self.assertTrue(plan["validation_warnings"])
        self.assertNotIn("0.9亿元", str(plan["sections"][0]["planned_claims"]))

    def test_planner_allows_year_and_percent_from_reportable_data_fields(self):
        state = self.make_state()
        state["data_points"][0].update(
            {"value": 18.7, "unit": "%", "year": 2025}
        )
        synthesis = SYNTHESIS.build_research_synthesis(state)
        raw = {
            "sections": [
                {
                    "section_id": "s1",
                    "planned_claims": [
                        {
                            "claim": "2025年需求指数同比增长18.7%",
                            "evidence_ids": ["dp1"],
                            "hypothesis_ids": [],
                        }
                    ],
                }
            ]
        }

        plan = PLANNER.NarrativePlanner.resolve(raw, synthesis)

        self.assertEqual(
            plan["sections"][0]["planned_claims"][0]["claim"],
            "2025年需求指数同比增长18.7%",
        )

    def test_figure_binding_flattens_lineage_and_refuses_cross_section_plan(self):
        state = self.make_state()
        state["charts"].append(
            {
                "id": "c_forged_value",
                "title": "伪造数值图",
                "type": "bar",
                "input_data_ids": ["dp1"],
                "input_evidence_ids": ["f1"],
                "related_sections": ["s1"],
                "echarts_option": {
                    "series": [{"type": "bar", "data": [999]}]
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        plan = {
            "sections": [
                {"section_id": "s1", "figure_ids": []},
                {"section_id": "s2", "figure_ids": ["c1"]},
            ]
        }
        manifest = FIGURES.build_figure_manifest(state, plan)

        self.assertEqual(len(manifest), 1)
        self.assertEqual(manifest[0]["chart_id"], "c1")
        self.assertEqual(manifest[0]["section_id"], "s1")
        self.assertEqual(manifest[0]["input_evidence_ids"], ["f1"])
        self.assertNotIn("ts1", manifest[0]["input_evidence_ids"])
        self.assertNotIn(
            "c_forged_value", [item["chart_id"] for item in manifest]
        )

    def test_recursive_source_authorization_survives_multi_hop_lineage(self):
        state = self.make_state()
        state["derived_artifacts"].append(
            {
                "id": "d2",
                "artifact_type": "quantitative_analysis_output",
                "output": "基于上一层计算的二次分析，需求指数为88点",
                "related_sections": ["s1"],
                "input_evidence_ids": ["d1"],
                "execution_success": True,
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        state["charts"].append(
            {
                "id": "c_recursive",
                "title": "多跳来源图",
                "type": "bar",
                "input_evidence_ids": ["d2"],
                "echarts_option": {
                    "series": [{"type": "bar", "data": [88]}]
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )

        manifest = FIGURES.build_figure_manifest(state)
        recursive = next(
            item for item in manifest if item["chart_id"] == "c_recursive"
        )
        resolver = MODULES["quality_pipeline"].CitationResolver(state)
        sources = resolver.sources_for_evidence(
            resolver.evidence_by_id("d2")
        )

        self.assertEqual(recursive["section_id"], "s1")
        self.assertEqual(recursive["input_evidence_ids"], ["d2"])
        self.assertEqual(
            [source["url"] for source in sources],
            ["https://real.example/f1"],
        )

    def test_figure_metadata_novel_numbers_reject_figure(self):
        state = self.make_state()
        state["charts"].append(
            {
                "id": "c_bad_title",
                "title": "2027年市场规模达9999亿元",
                "type": "line",
                "input_evidence_ids": ["ts1"],
                "related_sections": ["s1"],
                "echarts_option": {
                    "xAxis": {"data": [2025]},
                    "series": [{"type": "line", "data": [88]}],
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        state["charts"].append(
            {
                "id": "c_bad_caption",
                "title": "需求趋势",
                "caption": "预计2030年达到88888亿元",
                "type": "line",
                "input_evidence_ids": ["ts1"],
                "related_sections": ["s1"],
                "echarts_option": {
                    "xAxis": {"data": [2025]},
                    "series": [{"type": "line", "data": [88]}],
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        manifest = FIGURES.build_figure_manifest(state)
        manifest_ids = [item["chart_id"] for item in manifest]
        self.assertNotIn("c_bad_title", manifest_ids)
        self.assertNotIn("c_bad_caption", manifest_ids)

    def test_figure_metadata_lineage_numbers_are_authorized(self):
        state = self.make_state()
        state["charts"].append(
            {
                "id": "c_ok",
                "title": "2025年需求指数为88点",
                "caption": "2025年（点）",
                "purpose": "展示2025年指数88",
                "type": "line",
                "input_evidence_ids": ["ts1"],
                "related_sections": ["s1"],
                "echarts_option": {
                    "xAxis": {"data": [2025]},
                    "series": [{"type": "line", "data": [88]}],
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        manifest = FIGURES.build_figure_manifest(state)
        entry = next(item for item in manifest if item["chart_id"] == "c_ok")
        self.assertEqual(entry["title"], "2025年需求指数为88点")
        self.assertIn("2025年（点）", entry["caption"])

    def test_figure_metadata_without_numbers_still_passes(self):
        state = self.make_state()
        # Titles with no numeric tokens never need numeric authority.
        state["charts"].append(
            {
                "id": "c_plain",
                "title": "需求趋势图",
                "type": "line",
                "input_evidence_ids": ["ts1"],
                "related_sections": ["s1"],
                "echarts_option": {
                    "xAxis": {"data": [2025]},
                    "series": [{"type": "line", "data": [88]}],
                },
                "semantic_validation": "passed",
                "eligible_for_report": True,
            }
        )
        manifest = FIGURES.build_figure_manifest(state)
        self.assertIn(
            "c_plain", [item["chart_id"] for item in manifest]
        )

    def test_section_writer_retains_markers_until_deterministic_composition(self):
        state = self.make_state()

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": "正文 [[evidence:f1]]\n\n[[chart:c1]]",
                    "key_points": ["需求增长"],
                    "section_summary": "需求增长",
                }

        packet = {
            "section": {"id": "s1", "title": "市场"},
            "narrative": {},
            "hypotheses": [],
            "evidence": {"facts": []},
            "figures": [],
            "adjacent_context": {},
            "evidence_gaps": [],
            "allowed_evidence_ids": ["f1"],
            "allowed_chart_ids": ["c1"],
        }
        result = asyncio.run(
            SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                state, packet
            )
        )

        self.assertIsNotNone(result)
        self.assertIn("[[evidence:f1]]", result["content"])
        self.assertIn("[[chart:c1]]", result["content"])
        self.assertNotIn("https://", result["content"])
        self.assertEqual(result["used_evidence_ids"], ["f1"])
        self.assertTrue(result["source_ids"])

    def test_section_writer_allows_scoped_numbers_but_not_numeric_marker_ids(self):
        state = self.make_state()
        state["facts"] = [
            fact("999", "s1", "截至2025年，需求同比增长18.7%")
        ]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": (
                        "截至2025年，需求同比增长18.7% "
                        "[[evidence:999]]\n\n[[chart:777]]"
                    ),
                    "key_points": ["2025年同比增长18.7%"],
                    "section_summary": "2025年需求同比增长18.7%",
                }

        packet = {
            "section": {"id": "s1", "title": "市场"},
            "narrative": {},
            "hypotheses": [],
            "evidence": {
                "facts": [
                    {
                        "id": "999",
                        "kind": "fact",
                        "content": "截至2025年，需求同比增长18.7%",
                        "credibility_score": 0.9,
                    }
                ]
            },
            "figures": [],
            "adjacent_context": {},
            "evidence_gaps": [],
            "allowed_evidence_ids": ["999"],
            "allowed_chart_ids": ["777"],
        }

        result = asyncio.run(
            SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                state, packet
            )
        )

        self.assertIn("2025年", result["content"])
        self.assertIn("18.7%", result["content"])
        self.assertIn("[[evidence:999]]", result["content"])
        self.assertIn("[[chart:777]]", result["content"])

    def _writer_packet(self, evidence, allowed_evidence_ids):
        return {
            "section": {"id": "s1", "title": "市场"},
            "narrative": {},
            "hypotheses": [],
            "evidence": evidence,
            "figures": [],
            "adjacent_context": {},
            "evidence_gaps": [],
            "allowed_evidence_ids": allowed_evidence_ids,
            "allowed_chart_ids": [],
        }

    def test_section_writer_rejects_number_attributed_to_wrong_evidence(self):
        state = self.make_state()
        state["facts"] = [
            fact("a", "s1", "增长率18.7%"),
            fact("b", "s1", "利润率5%"),
        ]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                # The number belongs to evidence A but the claim cites B.
                return {
                    "content": "该业务利润率约18.7% [[evidence:b]]",
                    "key_points": ["利润率改善"],
                    "section_summary": "利润率改善",
                }

        packet = self._writer_packet(
            {
                "facts": [
                    {"id": "a", "kind": "fact", "content": "增长率18.7%"},
                    {"id": "b", "kind": "fact", "content": "利润率5%"},
                ]
            },
            ["a", "b"],
        )
        with self.assertRaises(SECTION_WRITER.NumericAuthorityViolation):
            asyncio.run(
                SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                    state, packet
                )
            )

    def test_section_writer_accepts_correct_marker_local_attribution(self):
        state = self.make_state()
        state["facts"] = [
            fact("a", "s1", "增长率18.7%"),
            fact("b", "s1", "利润率5%"),
        ]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": (
                        "增长率18.7% [[evidence:a]]，利润率5% [[evidence:b]]"
                    ),
                    "key_points": ["增长率与利润率分化"],
                    "section_summary": "增长率与利润率分化",
                }

        packet = self._writer_packet(
            {
                "facts": [
                    {"id": "a", "kind": "fact", "content": "增长率18.7%"},
                    {"id": "b", "kind": "fact", "content": "利润率5%"},
                ]
            },
            ["a", "b"],
        )
        result = asyncio.run(
            SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                state, packet
            )
        )
        self.assertIsNotNone(result)
        self.assertEqual(
            result["used_evidence_ids"], ["a", "b"]
        )

    def test_section_writer_lineage_authorizes_derived_citation_numbers(self):
        state = self.make_state()
        state["facts"] = [fact("f1", "s1", "需求指数为88点")]
        state["derived_artifacts"] = [
            {
                "id": "d1",
                "artifact_type": "quantitative_analysis_output",
                "output": "趋势计算得88",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f1"],
                "eligible_for_report": True,
            }
        ]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": "计算结果显示需求指数达到88点 [[evidence:d1]]",
                    "key_points": ["需求指数88点"],
                    "section_summary": "需求指数88点",
                }

        packet = self._writer_packet(
            {
                "derived_artifacts": [
                    {
                        "id": "d1",
                        "kind": "derived_artifact",
                        "output": "趋势计算得88",
                        "input_evidence_ids": ["f1"],
                    }
                ]
            },
            ["d1"],
        )
        result = asyncio.run(
            SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                state, packet
            )
        )
        self.assertIsNotNone(result)
        self.assertEqual(result["used_evidence_ids"], ["d1"])

    def test_section_writer_uncited_trailing_prose_uses_section_authority(self):
        state = self.make_state()
        state["facts"] = [fact("a", "s1", "增长率18.7%")]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": (
                        "结论 [[evidence:a]]\n\n"
                        "段落外的市场规模达到99亿元"
                    ),
                    "key_points": ["结论"],
                    "section_summary": "结论",
                }

        packet = self._writer_packet(
            {"facts": [{"id": "a", "kind": "fact", "content": "增长率18.7%"}]},
            ["a"],
        )
        with self.assertRaises(SECTION_WRITER.NumericAuthorityViolation):
            asyncio.run(
                SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                    state, packet
                )
            )

        class OwnerKnown:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "content": (
                        "结论 [[evidence:a]]\n\n"
                        "段落外仍可引用章节级数字18.7%"
                    ),
                    "key_points": ["结论"],
                    "section_summary": "结论",
                }

        result = asyncio.run(
            SECTION_WRITER.EvidenceScopedSectionWriter(OwnerKnown()).write(
                state, packet
            )
        )
        self.assertIsNotNone(result)

    def test_section_writer_rewrite_path_uses_marker_local_authority(self):
        state = self.make_state()
        state["facts"] = [
            fact("a", "s1", "增长率18.7%"),
            fact("b", "s1", "利润率5%"),
        ]

        class Owner:
            async def call_llm(self, **_kwargs):
                return "model-response"

            @staticmethod
            def parse_json_response(_response):
                return {
                    "revised_content": "利润率约18.7% [[evidence:b]]",
                    "key_points": ["利润率改善"],
                    "section_summary": "利润率改善",
                }

        packet = self._writer_packet(
            {
                "facts": [
                    {"id": "a", "kind": "fact", "content": "增长率18.7%"},
                    {"id": "b", "kind": "fact", "content": "利润率5%"},
                ]
            },
            ["a", "b"],
        )
        packet["original_content"] = "原文 [[evidence:b]]"
        with self.assertRaises(SECTION_WRITER.NumericAuthorityViolation):
            asyncio.run(
                SECTION_WRITER.EvidenceScopedSectionWriter(Owner()).write(
                    state, packet, rewrite=True
                )
            )

    def test_section_packet_keeps_scope_and_hypothesis_non_evidentiary(self):
        state = self.make_state()
        state["data_points"][0].update(
            {"source": "Model invented", "source_name": "Model invented data"}
        )
        state["insight_records"][0].update(
            {"source": "Model invented", "source_name": "Model invented insight"}
        )
        state["derived_artifacts"][0].update(
            {"source": "Model invented", "source_name": "Model invented artifact"}
        )
        state["facts"].append(
            {
                "id": "f_unresolved",
                "content": "没有可追溯来源的材料",
                "related_sections": ["s1"],
            }
        )
        synthesis = SYNTHESIS.build_research_synthesis(state)
        plan = PLANNER.NarrativePlanner.resolve("invalid", synthesis)
        manifest = FIGURES.build_figure_manifest(state, plan)
        packet = PACKETS.SectionPacketBuilder().build(
            state, state["outline"][0], plan, manifest
        )

        self.assertIn("f1", packet["allowed_evidence_ids"])
        self.assertNotIn("f2", packet["allowed_evidence_ids"])
        self.assertNotIn("f_unresolved", packet["allowed_evidence_ids"])
        self.assertNotIn(
            "f_unresolved",
            [item["id"] for item in packet["evidence"]["facts"]],
        )

        unresolved_only = self.make_state()
        unresolved_only["facts"] = [
            {
                "id": "f_unresolved",
                "content": "没有可追溯来源的材料",
                "related_sections": ["s1"],
            }
        ]
        unresolved_only["data_points"] = []
        unresolved_only["insight_records"] = []
        unresolved_only["derived_artifacts"] = []
        unresolved_plan = PLANNER.NarrativePlanner.fallback(
            SYNTHESIS.build_research_synthesis(unresolved_only)
        )
        unresolved_packet = PACKETS.SectionPacketBuilder().build(
            unresolved_only,
            unresolved_only["outline"][0],
            unresolved_plan,
            [],
        )
        self.assertEqual(unresolved_packet["allowed_evidence_ids"], [])
        self.assertTrue(unresolved_packet["evidence_gaps"])
        self.assertTrue(
            any(
                gap.get("section_id") == "s1"
                and gap.get("status") == "OPEN"
                for gap in unresolved_only["evidence_gaps"]
            )
        )
        self.assertEqual(packet["allowed_chart_ids"], ["c1"])
        self.assertEqual(packet["figures"][0]["input_evidence_ids"], ["f1"])
        self.assertEqual(packet["hypotheses"][0]["hypothesis_id"], "h1")
        self.assertFalse(packet["hypotheses"][0]["citation_authority"])
        for internal_number in (
            "support_score",
            "refute_score",
            "independent_support_sources",
            "independent_refute_sources",
        ):
            self.assertNotIn(internal_number, packet["hypotheses"][0])
        self.assertNotIn("credibility_score", packet["evidence"]["facts"][0])
        self.assertNotIn("source_url", packet["evidence"]["facts"][0])
        self.assertEqual(packet["evidence"]["facts"][0]["source_name"], "Official")
        for field in ("data_points", "insights", "derived_artifacts"):
            self.assertEqual(packet["evidence"][field][0]["source_name"], "Official")
            self.assertNotIn("source", packet["evidence"][field][0])
            self.assertNotIn("Model invented", str(packet["evidence"][field][0]))

    def test_packet_denies_citation_authority_to_colliding_data_point(self):
        state = self.make_state()
        # Canonical fact "f1" belongs to s1 only. A transient data point in
        # another collection reuses the same ID, belongs to s2, and carries
        # no lineage of its own: s2 must not inherit the fact's authority.
        state["data_points"].append(
            {
                "id": "f1",
                "name": "碰撞数据点",
                "value": 77,
                "related_sections": ["s2"],
                "input_evidence_ids": [],
            }
        )
        manifest = FIGURES.build_figure_manifest(state)
        packet = PACKETS.SectionPacketBuilder().build(
            state, state["outline"][1], {}, manifest
        )

        self.assertNotIn("f1", packet["allowed_evidence_ids"])
        self.assertEqual(packet["evidence"]["data_points"], [])

    def test_packet_allows_colliding_data_point_with_its_own_lineage(self):
        state = self.make_state()
        # Same ID collision, but the transient record has its own lineage to
        # the section's canonical fact f2, so it inherits through that
        # lineage instead of through the colliding fact f1.
        state["data_points"].append(
            {
                "id": "f1",
                "name": "碰撞数据点",
                "value": 77,
                "related_sections": ["s2"],
                "input_evidence_ids": ["f2"],
            }
        )
        manifest = FIGURES.build_figure_manifest(state)
        packet = PACKETS.SectionPacketBuilder().build(
            state, state["outline"][1], {}, manifest
        )

        self.assertIn("f1", packet["allowed_evidence_ids"])
        self.assertIn("f2", packet["allowed_evidence_ids"])
        self.assertEqual(
            [item["id"] for item in packet["evidence"]["data_points"]], ["f1"]
        )

    def test_marker_and_editor_validators_are_scoped(self):
        self.assertEqual(
            VALIDATORS.reportable_numeric_tokens(
                {
                    "data": [
                        {
                            "id": "999",
                            "value": 88,
                            "confidence": 0.9,
                            "metadata": {"review_count": 7},
                        }
                    ]
                }
            ),
            {"88e0"},
        )
        checked = VALIDATORS.validate_section_markers(
            (
                "正文 [[evidence:f1]] [[evidence:f2]]\n"
                "[[chart:c1]]\n"
                "[[chart:c1]]\n"
                "[[chart:ghost]]\n"
                "行内 [[chart:c1]] 与代码 `[[chart:c1]]` 保持原样\n"
                "https://evil.example/a"
            ),
            allowed_evidence_ids=["f1"],
            allowed_chart_ids=["c1"],
        )
        self.assertEqual(checked["used_evidence_ids"], ["f1"])
        self.assertEqual(checked["used_chart_ids"], ["c1"])
        self.assertIn("unresolved evidence", checked["content"])
        self.assertNotIn("[[chart:ghost]]", checked["content"])
        self.assertNotIn("evil.example", checked["content"])
        self.assertFalse(checked["valid"])
        # Inline prose and inline code markers are inert under the shared
        # standalone chart marker contract.
        self.assertIn(
            "行内 [[chart:c1]] 与代码 `[[chart:c1]]` 保持原样",
            checked["content"],
        )

        unsafe = VALIDATORS.validate_section_markers(
            (
                "[脚本](javascript:alert(1))\n"
                "[文件](file:///etc/passwd)\n"
                "[外站](//evil.example/x)\n"
                "<img src=x onerror=alert(1)>\n"
                "[[evidence:<svg onload=alert(1)>]]"
            ),
            allowed_evidence_ids=["f1"],
            allowed_chart_ids=[],
        )
        self.assertFalse(unsafe["valid"])
        self.assertTrue(unsafe["unsafe_markup"])
        self.assertNotIn("javascript:", unsafe["content"])
        self.assertNotIn("file:", unsafe["content"])
        self.assertNotIn("//evil.example", unsafe["content"])
        self.assertNotIn("<img", unsafe["content"])
        self.assertNotIn("<svg", unsafe["content"])

        actions = VALIDATORS.validate_editorial_actions(
            {
                "actions": [
                    {
                        "target_section": "s1",
                        "type": "strengthen_claim",
                        "instruction": "补强分析",
                        "allowed_evidence_ids": ["f2"],
                    }
                ],
                "final_report": "editor must not have this authority",
            },
            allowed_evidence_by_section={"s1": ["f1"], "s2": ["f2"]},
        )
        self.assertEqual(actions, [])

    def test_chart_marker_contract_is_shared_and_fence_aware(self):
        qp = MODULES["quality_pipeline"]
        content = (
            "[[chart:c1]]\n\n"
            "```text\n[[chart:c1]]\n```\n\n"
            "`[[chart:c1]]` 行内 [[chart:c1]]\n\n"
            "    [[chart:c1]]\n\n"
            "[[chart:_bad]]\n"
            "[[chart:" + "x" * 129 + "]]\n"
        )
        self.assertEqual(qp.standalone_chart_markers(content), ["c1"])
        self.assertEqual(
            VALIDATORS.extract_chart_markers(content), ["c1"]
        )

        checked = VALIDATORS.validate_section_markers(
            content, allowed_evidence_ids=[], allowed_chart_ids=["c1"]
        )
        self.assertEqual(checked["used_chart_ids"], ["c1"])
        self.assertEqual(checked["invalid_chart_ids"], [])
        # Fenced, inline code, inline prose, indented, and bad-ID occurrences
        # remain literal text: only the standalone line was recognized.
        self.assertIn("```text\n[[chart:c1]]\n```", checked["content"])
        self.assertIn("`[[chart:c1]]` 行内 [[chart:c1]]", checked["content"])
        self.assertIn("    [[chart:c1]]", checked["content"])
        self.assertIn("[[chart:_bad]]", checked["content"])
        self.assertIn("[[chart:" + "x" * 129 + "]]", checked["content"])

    def test_global_editor_returns_actions_without_mutating_drafts(self):
        state = self.make_state()
        synthesis = SYNTHESIS.build_research_synthesis(state)
        plan = PLANNER.NarrativePlanner.resolve("invalid", synthesis)
        manifest = FIGURES.build_figure_manifest(state, plan)
        packets = {
            section["id"]: PACKETS.SectionPacketBuilder().build(
                state, section, plan, manifest
            )
            for section in state["outline"]
        }
        repeated = "这是一条足够长并且会在两个章节中被完全重复用于检测的分析性句子。"
        drafts = {"s1": repeated, "s2": repeated}
        before = dict(drafts)
        actions = EDITOR.GlobalEditor.resolve(
            {"final_report": "forbidden full rewrite"},
            report_plan=plan,
            draft_sections=drafts,
            section_packets=packets,
            figure_manifest=manifest,
        )

        self.assertEqual(drafts, before)
        self.assertTrue(
            any(
                action["type"] == "remove_redundancy"
                and action["target_section"] == "s2"
                for action in actions
            )
        )
        self.assertTrue(all("final_report" not in action for action in actions))

    def test_composer_is_deterministic_and_keeps_only_approved_markers(self):
        state = self.make_state()
        synthesis = SYNTHESIS.build_research_synthesis(state)
        plan = PLANNER.NarrativePlanner.resolve("invalid", synthesis)
        state["report_plan"] = plan
        state["draft_sections"] = {
            "s1": "市场判断 [[evidence:f1]]\n\n[[chart:c1]]\n\n[[chart:ghost]]",
            "s2": "竞争判断 [[evidence:f2]]",
        }
        state["section_provenance"] = {
            "s1": {"evidence_ids": ["f1"]},
            "s2": {"evidence_ids": ["f2"]},
        }
        first = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan=plan
        )
        first_digest = state["final_report_sha256"]
        second = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan=plan
        )

        self.assertEqual(first, second)
        self.assertEqual(first_digest, state["final_report_sha256"])
        self.assertIn("https://real.example/f1", first)
        self.assertIn("[[chart:c1]]", first)
        self.assertNotIn("[[chart:ghost]]", first)
        self.assertEqual([item["chart_id"] for item in state["figure_manifest"]], ["c1"])

    def test_composer_recovers_only_unambiguous_legacy_canonical_links(self):
        state = self.make_state()
        state["outline"] = [state["outline"][0]]
        state["charts"] = []
        plan = PLANNER.NarrativePlanner.fallback(
            SYNTHESIS.build_research_synthesis(state)
        )
        state["report_plan"] = plan
        state["draft_sections"] = {
            "s1": (
                "历史结论 [Official](https://real.example/f1)；"
                "同 URL 错误标签 [Impostor](https://real.example/f1)；"
                "伪造链接 [Fake](https://evil.example/model)；"
                "伪装图片 ![Official](https://real.example/f1)"
            )
        }
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}

        report = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan=plan
        )
        body = report.split("## 参考文献", 1)[0]

        self.assertIn("[Official](https://real.example/f1)", body)
        self.assertEqual(body.count("https://real.example/f1"), 1)
        self.assertNotIn("evil.example", body)
        self.assertNotIn("![Official]", body)

        ambiguous = self.make_state()
        ambiguous["outline"] = [ambiguous["outline"][0]]
        ambiguous["charts"] = []
        alias = fact("f1_alias", "s1", "同一来源的另一条事实")
        alias["source_url"] = "https://real.example/f1"
        ambiguous["facts"].append(alias)
        ambiguous_plan = PLANNER.NarrativePlanner.fallback(
            SYNTHESIS.build_research_synthesis(ambiguous)
        )
        ambiguous["report_plan"] = ambiguous_plan
        ambiguous["draft_sections"] = {
            "s1": "无法判定所属事实 [Official](https://real.example/f1)"
        }
        ambiguous["section_provenance"] = {
            "s1": {"evidence_ids": ["f1", "f1_alias"]}
        }

        ambiguous_report = COMPOSER.DeterministicReportComposer.compose(
            ambiguous, report_plan=ambiguous_plan
        )
        ambiguous_body = ambiguous_report.split("## 参考文献", 1)[0]
        self.assertNotIn("https://real.example/f1", ambiguous_body)


if __name__ == "__main__":
    unittest.main()
