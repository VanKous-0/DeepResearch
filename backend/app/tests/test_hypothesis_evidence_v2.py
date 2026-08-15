"""Determinism and preservation tests for Hypothesis / Evidence V2."""

import copy
import importlib.util
import sys
import unittest
from pathlib import Path


EVIDENCE_PATH = (
    Path(__file__).resolve().parents[1]
    / "service"
    / "deep_research_v2"
    / "evidence.py"
)
SPEC = importlib.util.spec_from_file_location("deep_research_evidence_v2", EVIDENCE_PATH)
EVIDENCE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = EVIDENCE
SPEC.loader.exec_module(EVIDENCE)

aggregate_hypothesis_status = EVIDENCE.aggregate_hypothesis_status
normalize_llm_fact = EVIDENCE.normalize_llm_fact
score_credibility = EVIDENCE.score_credibility


def evidence_fact(
    fact_id,
    stance,
    strength="STRONG",
    credibility=0.9,
    source_url=None,
    canonical_source=None,
):
    metadata = {}
    if canonical_source:
        metadata["canonical_source_id"] = canonical_source
    return {
        "id": fact_id,
        "content": f"canonical content for {fact_id}",
        "source_url": source_url or f"https://source-{fact_id}.example/item",
        "source_name": f"Source {fact_id}",
        "credibility_score": credibility,
        "credibility_features": {"source_type": "report"},
        "related_hypothesis": "h_1",
        "hypothesis_stance": stance,
        "evidence_strength": strength,
        "evidence_span": f"span {fact_id}",
        "evidence_reason": f"reason {fact_id}",
        "metadata": metadata,
    }


class HypothesisEvidenceV2Tests(unittest.TestCase):
    def test_order_invariance_with_six_refutes_and_two_supports(self):
        facts = [
            evidence_fact(f"r{i}", "refutes") for i in range(6)
        ] + [evidence_fact(f"s{i}", "supports") for i in range(2)]
        orders = [facts, list(reversed(facts)), facts[3:] + facts[:3]]

        results = [aggregate_hypothesis_status("h_1", order) for order in orders]
        for result in results:
            self.assertEqual(result["status"], "refuted")
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])

    def test_balanced_independent_strong_evidence_is_contested(self):
        facts = [
            evidence_fact(f"s{i}", "supports") for i in range(3)
        ] + [evidence_fact(f"r{i}", "refutes") for i in range(3)]

        result = aggregate_hypothesis_status("h_1", facts)

        self.assertEqual(result["status"], "contested")
        self.assertEqual(result["independent_support_sources"], 3)
        self.assertEqual(result["independent_refute_sources"], 3)

    def test_same_canonical_source_cannot_vote_repeatedly(self):
        facts = [
            evidence_fact(
                f"s{i}",
                "supports",
                source_url=f"https://mirror-{i}.example/reprint",
                canonical_source="original-report-7",
            )
            for i in range(3)
        ] + [evidence_fact(f"r{i}", "refutes") for i in range(2)]

        result = aggregate_hypothesis_status("h_1", facts)

        self.assertNotEqual(result["status"], "supported")
        self.assertEqual(result["independent_support_sources"], 1)
        self.assertEqual(result["support_score"], 0.9)
        self.assertEqual(len(result["supporting_fact_ids"]), 3)

    def test_exact_fact_id_and_source_url_are_suppressed(self):
        duplicate = evidence_fact(
            "same-id", "supports", source_url="https://same.example/report"
        )
        facts = [
            duplicate,
            copy.deepcopy(duplicate),
            evidence_fact(
                "same-url-2",
                "supports",
                source_url="https://same.example/report",
            ),
        ]

        result = aggregate_hypothesis_status("h_1", facts)

        self.assertEqual(result["support_score"], 0.9)
        self.assertEqual(result["independent_support_sources"], 1)
        self.assertEqual(result["supporting_fact_ids"], ["same-id", "same-url-2"])

    def test_two_independent_moderate_facts_can_support(self):
        facts = [
            evidence_fact("s1", "supports", "MODERATE", 0.9),
            evidence_fact("s2", "supports", "MODERATE", 0.9),
        ]

        result = aggregate_hypothesis_status("h_1", facts)

        self.assertEqual(result["status"], "supported")


    def test_high_credibility_weak_does_not_beat_strong(self):
        facts = [
            evidence_fact("weak", "supports", "WEAK", 0.98),
            evidence_fact("strong", "refutes", "STRONG", 0.85),
        ]

        result = aggregate_hypothesis_status("h_1", facts)

        self.assertLess(result["support_score"], result["refute_score"])
        self.assertEqual(result["support_score"], 0.245)

    def test_one_weak_support_remains_unverified(self):
        result = aggregate_hypothesis_status(
            "h_1", [evidence_fact("weak", "supports", "WEAK", 0.98)]
        )

        self.assertEqual(result["status"], "unverified")

    def test_canonical_fact_is_preserved_and_referenced_by_id(self):
        fact = evidence_fact(
            "canonical",
            "supports",
            "MODERATE",
            0.83,
            source_url="https://official.example/data",
        )
        before = copy.deepcopy(fact)

        result = aggregate_hypothesis_status("h_1", [fact])

        self.assertEqual(fact, before)
        self.assertEqual(result["supporting_fact_ids"], ["canonical"])
        for field in (
            "id",
            "credibility_score",
            "source_url",
            "hypothesis_stance",
            "evidence_strength",
        ):
            self.assertEqual(fact[field], before[field])

    def test_neutral_evidence_does_not_vote(self):
        result = aggregate_hypothesis_status(
            "h_1", [evidence_fact("neutral", "neutral", "STRONG", 1.0)]
        )

        self.assertEqual(result["status"], "unverified")
        self.assertEqual(result["support_score"], 0.0)
        self.assertEqual(result["refute_score"], 0.0)
        self.assertEqual(result["supporting_fact_ids"], [])
        self.assertEqual(result["refuting_fact_ids"], [])

    def test_scorer_and_aggregator_are_repeatable(self):
        features = {
            "source_type": "academic",
            "has_source_url": True,
            "has_publication_date": True,
            "has_author_metadata": True,
            "has_doi": True,
            "is_primary_source": True,
            "contains_original_data": True,
            "has_clear_methodology": True,
            "is_opinion_or_commentary": False,
            "claim_is_directly_attributed": True,
        }
        facts = [
            evidence_fact("s1", "supports", "MODERATE", 0.8),
            evidence_fact("s2", "supports", "STRONG", 0.9),
        ]

        scores = [score_credibility(features) for _ in range(10)]
        results = [aggregate_hypothesis_status("h_1", facts) for _ in range(10)]

        self.assertEqual(len(set(scores)), 1)
        self.assertTrue(0.0 <= scores[0] <= 1.0)
        self.assertTrue(all(result == results[0] for result in results))

    def test_invalid_free_text_stance_cannot_control_branching(self):
        normalized = normalize_llm_fact(
            {
                "content": "事实",
                "related_hypothesis": "h_1",
                "evidence_assessment": {
                    "stance": "probably supports",
                    "strength": "STRONG",
                    "evidence_span": "片段",
                    "reason": "理由",
                },
            }
        )

        self.assertIsNotNone(normalized)
        self.assertEqual(normalized["evidence_assessment"]["stance"], "neutral")
        self.assertEqual(normalized["evidence_assessment"]["strength"], "NONE")


if __name__ == "__main__":
    unittest.main()
