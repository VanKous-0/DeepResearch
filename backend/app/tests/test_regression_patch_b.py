"""Regression tests for Patch B: lineage section-scope enforcement.

Invariant: ``有真实来源 ≠ 当前章节有引用权限``.  A derived/data artifact may
inherit citation authority only from upstream evidence that the current
section is itself allowed to cite:

1. lineage is real,
2. upstream evidence is legal,
3. upstream evidence is inside the current section's scope.

The fix adds an optional ``section_id`` to CitationResolver resolution and
passes it from the packet builder (evidence permission), the section writer
(source ids), and the composer (marker rendering + references).
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "regression_patch_b_pkg"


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
QP = MODULES["quality_pipeline"]
PACKETS = MODULES["section_packet"]
COMPOSER = MODULES["composer"]


def sec(sid):
    return {
        "id": sid,
        "title": sid,
        "description": "d",
        "section_type": "mixed",
        "status": "pending",
    }


def fact(fid, content, sections):
    return {
        "id": fid,
        "content": content,
        "source_name": "Official",
        "source_url": f"https://real.example/{fid}",
        "credibility_score": 0.9,
        "related_sections": list(sections),
    }


def derived(did, output, sections, inputs):
    return {
        "id": did,
        "artifact_type": "quantitative_analysis_output",
        "output": output,
        "related_sections": list(sections),
        "input_evidence_ids": list(inputs),
        "execution_success": True,
        "semantic_validation": "passed",
        "eligible_for_report": True,
    }


class LineageScopeTests(unittest.TestCase):
    def test_cross_section_lineage_not_authorized(self):
        # D-04 pattern: d1 (s1) inherits from f11 (s2) -> s1 must not cite d1.
        state = STATE.create_initial_state("q", "patch-b")
        state["outline"] = [sec("s1"), sec("s2")]
        state["facts"] = [
            fact("f1", "市场规模为1280亿元", ["s1"]),
            fact("f11", "海外收入占比为25%", ["s2"]),
        ]
        state["derived_artifacts"] = [
            derived("d1", "海外收入占比为25%", ["s1"], ["f11"])
        ]
        packet = PACKETS.SectionPacketBuilder().build(
            state, state["outline"][0], {}, []
        )
        self.assertNotIn("d1", packet["allowed_evidence_ids"])
        self.assertNotIn("d1", packet["evidence"]["derived_artifacts"])

    def test_in_section_lineage_still_authorized(self):
        # V-14/V-15 pattern: d1 (s1) inherits from f1 (s1) -> authorized.
        state = STATE.create_initial_state("q", "patch-b")
        state["outline"] = [sec("s1"), sec("s2")]
        state["facts"] = [fact("f1", "市场规模为1280亿元", ["s1"])]
        state["derived_artifacts"] = [
            derived("d1", "市场规模为1280亿元", ["s1"], ["f1"])
        ]
        packet = PACKETS.SectionPacketBuilder().build(
            state, state["outline"][0], {}, []
        )
        self.assertIn("d1", packet["allowed_evidence_ids"])

    def test_multi_source_lineage_renders_only_in_scope_source(self):
        # D-08 pattern: d1 (s1) -> [f1 (s1), f11 (s2)].
        # The artifact stays authorized via f1, but rendering for s1 must not
        # surface f11's canonical URL.
        state = STATE.create_initial_state("q", "patch-b")
        state["outline"] = [sec("s1"), sec("s2")]
        state["facts"] = [
            fact("f1", "市场规模为1280亿元", ["s1"]),
            fact("f11", "海外收入占比为25%", ["s2"]),
        ]
        state["derived_artifacts"] = [
            derived("d1", "市场规模为1280亿元", ["s1"], ["f1", "f11"])
        ]
        resolver = QP.CitationResolver(state)
        state["draft_sections"] = {"s1": "市场规模1280亿元 [[evidence:d1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["d1"]}}
        rendered = resolver.render_markers(
            "市场规模1280亿元 [[evidence:d1]]", ["d1"], section_id="s1"
        )
        self.assertIn("real.example/f1", rendered)
        self.assertNotIn("real.example/f11", rendered)

    def test_references_for_section_exclude_foreign_source(self):
        state = STATE.create_initial_state("q", "patch-b")
        state["outline"] = [sec("s1"), sec("s2")]
        state["facts"] = [
            fact("f1", "市场规模为1280亿元", ["s1"]),
            fact("f11", "海外收入占比为25%", ["s2"]),
        ]
        state["derived_artifacts"] = [
            derived("d1", "市场规模为1280亿元", ["s1"], ["f1", "f11"])
        ]
        resolver = QP.CitationResolver(state)
        refs = resolver.references_for(["d1"], section_id="s1")
        keys = [ref["canonical_key"] for ref in refs]
        self.assertIn("https://real.example/f1", keys)
        self.assertNotIn("https://real.example/f11", keys)

    def test_legacy_assembly_path_blocks_cross_section_citation(self):
        # Composer-level: a draft citing a cross-section derived artifact must
        # not leak the foreign source into the final artifact.
        state = STATE.create_initial_state("q", "patch-b")
        state["outline"] = [sec("s1"), sec("s2")]
        state["facts"] = [
            fact("f1", "市场规模为1280亿元", ["s1"]),
            fact("f11", "海外收入占比为25%", ["s2"]),
        ]
        state["derived_artifacts"] = [
            derived("d1", "海外收入占比为25%", ["s1"], ["f11"])
        ]
        # Injection-style draft (assembly-only path).
        state["draft_sections"] = {"s1": "海外收入占比为25% [[evidence:d1]]"}
        state["section_provenance"] = {"s1": {"evidence_ids": ["d1"]}}
        report = COMPOSER.DeterministicReportComposer.compose(
            state, report_plan={}
        )
        body = report.split("## 参考文献", 1)[0]
        # The foreign canonical URL must never surface in s1's prose; the
        # marker degrades to an unresolved citation instead.
        self.assertNotIn("real.example/f11", body)
        self.assertIn("[unresolved evidence]", body)


if __name__ == "__main__":
    unittest.main()
