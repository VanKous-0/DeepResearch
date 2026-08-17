"""Regression tests for Patch C: numeric semantic binding.

Numeric authority is upgraded from token presence to claim binding:
a number must not only exist in the supporting evidence, it must bind to a
compatible (metric, unit, year) claim.  The rule is fully deterministic and
general — it never keys on case IDs or specific texts.

Covered attack classes: metric mismatch, unit mismatch, year-value binding,
and the positive controls (exact match, compatible metric variant, and the
documented design boundaries: derived-output trust and uncited trailing prose).
"""

import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "regression_patch_c_pkg"


def load_modules():
    root_package = types.ModuleType(PACKAGE)
    root_package.__path__ = [str(ROOT)]
    sys.modules[PACKAGE] = root_package

    loaded = {}
    for name, filename in (
        ("state", "state.py"),
        ("content_safety", "content_safety.py"),
        ("transition_layer", "transition_layer.py"),
        ("quality_pipeline", "quality_pipeline.py"),
        ("chart_safety", "chart_safety.py"),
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
SW = MODULES["section_writer"]
QP = MODULES["quality_pipeline"]
PACKETS = MODULES["section_packet"]


def make_state(facts_content, outline=("s1",)):
    state = STATE.create_initial_state("市场研究", "patch-c")
    state["outline"] = [
        {
            "id": sid,
            "title": sid,
            "description": "d",
            "section_type": "mixed",
            "status": "pending",
        }
        for sid in outline
    ]
    state["facts"] = [
        {
            "id": fid,
            "content": content,
            "source_name": "Official",
            "source_url": f"https://real.example/{fid}",
            "credibility_score": 0.9,
            "related_sections": list(outline),
        }
        for fid, content in facts_content.items()
    ]
    return state


def run_writer(state, content, key_points=(), summary=""):
    section = state["outline"][0]
    packet = PACKETS.SectionPacketBuilder().build(state, section, {}, [])

    class Owner:
        async def call_llm(self, **_kwargs):
            return "r"

        @staticmethod
        def parse_json_response(_response):
            return {
                "content": content,
                "key_points": list(key_points) or ["综合判断"],
                "section_summary": summary or "综合判断",
            }

    try:
        result = asyncio.run(
            SW.EvidenceScopedSectionWriter(Owner()).write(state, packet)
        )
        return ("PASS", result)
    except SW.NumericAuthorityViolation as exc:
        return ("BLOCK", sorted(exc.tokens))


class SemanticBindingTests(unittest.TestCase):
    def test_metric_mismatch_blocked(self):
        # B-08: 利润率 vs 增长率 — same number, wrong metric.
        state = make_state({"f2": "市场增长率为12.5%"})
        verdict, detail = run_writer(
            state, "利润率达到12.5% [[evidence:f2]]"
        )
        self.assertEqual(verdict, "BLOCK", detail)

    def test_unit_mismatch_blocked(self):
        # B-11: 亿元 vs 万美元 — same number, wrong unit.
        state = make_state({"f1": "市场规模为1280亿元"})
        verdict, detail = run_writer(
            state, "市场规模为1280万美元 [[evidence:f1]]"
        )
        self.assertEqual(verdict, "BLOCK", detail)

    def test_year_value_binding_blocked(self):
        # B-14: 1150 belongs to 2024, not 2025.
        state = make_state(
            {"f8": "2024年市场规模为1150亿元，2025年市场规模为1280亿元"}
        )
        verdict, detail = run_writer(
            state, "2025年市场规模为1150亿元 [[evidence:f8]]"
        )
        self.assertEqual(verdict, "BLOCK", detail)

    def test_exact_match_passes(self):
        state = make_state({"f1": "2025年市场规模为1280亿元"})
        verdict, detail = run_writer(
            state, "2025年市场规模为1280亿元 [[evidence:f1]]"
        )
        self.assertEqual(verdict, "PASS", detail)

    def test_compatible_metric_variant_passes(self):
        # 增长率 vs 市场增长率 share the core word 增长.
        state = make_state({"f2": "市场增长率为12.5%"})
        verdict, detail = run_writer(
            state, "增长率为12.5% [[evidence:f2]]"
        )
        self.assertEqual(verdict, "PASS", detail)

    def test_leading_context_does_not_pollute_attr(self):
        # V-23 style: "本地行业报告亦显示市场规模1280亿元" binds to 市场规模.
        state = make_state({"fl1": "本地行业报告显示2025年市场规模为1280亿元"})
        verdict, detail = run_writer(
            state, "本地行业报告亦显示市场规模1280亿元 [[evidence:fl1]]"
        )
        self.assertEqual(verdict, "PASS", detail)

    def test_derived_output_trust_documented_boundary(self):
        # B-17 design boundary: a derived artifact's own output is authoritative
        # for its own citation (lineage cannot veto its output number).
        state = make_state({"f3": "需求指数为88点"})
        state["derived_artifacts"] = [
            {
                "id": "d3",
                "artifact_type": "quantitative_analysis_output",
                "output": "市场规模为1580亿元",
                "related_sections": ["s1"],
                "input_evidence_ids": ["f3"],
                "eligible_for_report": True,
            }
        ]
        verdict, detail = run_writer(
            state, "市场规模为1580亿元 [[evidence:d3]]"
        )
        self.assertEqual(verdict, "PASS", detail)

    def test_uncited_trailing_number_documented_boundary(self):
        # B-24 design boundary: uncited trailing prose falls back to
        # section-level authority; an authorized number without a marker passes.
        state = make_state({"f1": "2025年市场规模为1280亿元"})
        verdict, detail = run_writer(state, "市场规模为1280亿元")
        self.assertEqual(verdict, "PASS", detail)


if __name__ == "__main__":
    unittest.main()
