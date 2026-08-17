"""Regression tests for Patch A: final-artifact numeric revalidation.

The publish gate (DeterministicReportComposer._revalidate_final_artifacts) must
re-check section drafts and report components against the section's own
evidence scope right before ``final_report`` is assembled, using the same
production validators as the write-time guard.  This closes the V1 gap where a
draft that bypassed the write-time guard (e.g. injected directly into
``draft_sections``, like benchmark case B-35) leaked unsupported numbers into
the publishable artifact.
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "regression_patch_a_pkg"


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
COMPOSER = MODULES["composer"]


def make_state():
    state = STATE.create_initial_state("市场规模研究", "regression-patch-a")
    state["outline"] = [
        {
            "id": "s1",
            "title": "市场",
            "description": "分析市场",
            "section_type": "mixed",
            "status": "pending",
        }
    ]
    state["facts"] = [
        {
            "id": "f1",
            "content": "2025年市场规模为1280亿元",
            "source_name": "Official",
            "source_url": "https://real.example/f1",
            "credibility_score": 0.9,
            "related_sections": ["s1"],
        }
    ]
    return state


def compose_draft(state, content, provenance_ids):
    state["draft_sections"] = {"s1": content}
    state["section_provenance"] = {"s1": {"evidence_ids": list(provenance_ids)}}
    return COMPOSER.DeterministicReportComposer.compose(state, report_plan={})


class FinalRevalidationTests(unittest.TestCase):
    def test_blocks_unsupported_number_in_injected_draft(self):
        # B-35-style: the draft bypassed the write-time guard.
        state = make_state()
        report = compose_draft(
            state, "市场规模为1580亿元 [[evidence:f1]]", ["f1"]
        )
        body = report.split("## 参考文献", 1)[0]
        self.assertNotIn("1580", body)
        self.assertIn("无法由本章可追溯证据验证", body)
        self.assertEqual(state["final_revalidation"]["sections"]["s1"], ["158e1"])

    def test_passes_authorized_number_in_draft(self):
        state = make_state()
        report = compose_draft(
            state, "市场规模为1280亿元 [[evidence:f1]]", ["f1"]
        )
        self.assertIn("市场规模为1280亿元", report)
        self.assertNotIn("final_revalidation", state)

    def test_keeps_uncited_section_authorized_number(self):
        # Trailing uncited prose falls back to section-level authority.
        state = make_state()
        report = compose_draft(state, "2025年市场规模为1280亿元", [])
        self.assertIn("2025年市场规模为1280亿元", report)
        self.assertNotIn("final_revalidation", state)

    def test_drops_component_with_unsupported_number(self):
        state = make_state()
        state["draft_sections"] = {"s1": "市场规模1280亿元 [[evidence:f1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}
        state["report_components"] = {
            "executive_summary": {
                "content": "预计2027年市场规模达5000亿元 [[evidence:f1]]",
                "evidence_ids": ["f1"],
            },
            "outlook": {"content": "前景良好", "evidence_ids": []},
        }
        report = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan={}
        )
        self.assertNotIn("5000亿元", report)
        self.assertIn("前景良好", report)
        self.assertNotIn("executive_summary", state["report_components"])

    def test_keeps_component_with_authorized_number(self):
        state = make_state()
        state["draft_sections"] = {"s1": "市场规模1280亿元 [[evidence:f1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["f1"]}}
        state["report_components"] = {
            "executive_summary": {
                "content": "市场规模为1280亿元 [[evidence:f1]]",
                "evidence_ids": ["f1"],
            }
        }
        report = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan={}
        )
        self.assertIn("市场规模为1280亿元", report)
        self.assertNotIn("final_revalidation", state)


if __name__ == "__main__":
    unittest.main()
