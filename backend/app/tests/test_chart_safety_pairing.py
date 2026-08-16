"""Pairing-aware regression tests for chart data authorization."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
PACKAGE = "chart_safety_test_pkg"


def load_module():
    package = types.ModuleType(PACKAGE)
    package.__path__ = [str(ROOT)]
    sys.modules[PACKAGE] = package
    spec = importlib.util.spec_from_file_location(
        f"{PACKAGE}.chart_safety", ROOT / "chart_safety.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CHART = load_module()


class ChartPairingTests(unittest.TestCase):
    def test_valid_axis_series_pairing_passes(self):
        option = {
            "xAxis": {"data": ["2020", "2021"]},
            "series": [{"type": "line", "data": [3200, 4100]}],
        }
        records = [
            {
                "data": [
                    {"year": "2020", "value": 3200},
                    {"year": "2021", "value": 4100},
                ]
            }
        ]
        self.assertTrue(CHART.chart_data_matches_records(option, records))

    def test_swapped_axis_series_pairing_fails(self):
        option = {
            "xAxis": {"data": ["2020", "2021"]},
            "series": [{"type": "bar", "data": [200, 100]}],
        }
        records = [
            {
                "data": [
                    {"year": "2020", "value": 100},
                    {"year": "2021", "value": 200},
                ]
            }
        ]
        self.assertFalse(CHART.chart_data_matches_records(option, records))

    def test_swapped_pie_label_value_fails(self):
        option = {
            "series": [
                {
                    "type": "pie",
                    "data": [
                        {"name": "A", "value": 40},
                        {"name": "B", "value": 60},
                    ],
                }
            ]
        }
        records = [
            {
                "data": [
                    {"category": "A", "value": 60},
                    {"category": "B", "value": 40},
                ]
            }
        ]
        self.assertFalse(CHART.chart_data_matches_records(option, records))

    def test_valid_pie_label_value_passes(self):
        option = {
            "series": [
                {
                    "type": "pie",
                    "data": [
                        {"name": "A", "value": 40},
                        {"name": "B", "value": 60},
                    ],
                }
            ]
        }
        records = [
            {
                "data": [
                    {"category": "A", "value": 40},
                    {"category": "B", "value": 60},
                ]
            }
        ]
        self.assertTrue(CHART.chart_data_matches_records(option, records))

    def test_duplicate_value_exceeding_evidence_multiplicity_fails(self):
        option = {"series": [{"type": "bar", "data": [100, 100]}]}
        records = [{"value": 100}]
        self.assertFalse(CHART.chart_data_matches_records(option, records))

    def test_multiplicity_within_evidence_passes(self):
        option = {"series": [{"type": "bar", "data": [100, 100]}]}
        records = [{"value": 100}, {"value": 100}]
        self.assertTrue(CHART.chart_data_matches_records(option, records))

    def test_flat_evidence_falls_back_to_scalar_check(self):
        # Neither side carries structured pairs: legacy scalar behavior.
        option = {
            "xAxis": {"data": ["2020", "2021"]},
            "series": [{"type": "bar", "data": [100, 200]}],
        }
        records = [
            {"year": "2020", "value": 100},
            {"year": "2021", "value": 200},
        ]
        self.assertTrue(CHART.chart_data_matches_records(option, records))

    def test_graph_nodes_keep_scalar_semantics(self):
        option = {
            "series": [
                {
                    "type": "graph",
                    "nodes": [
                        {"name": "A", "value": 1},
                        {"name": "B", "value": 2},
                    ],
                    "links": [{"source": "A", "target": "B"}],
                }
            ]
        }
        records = [
            {"data": [{"category": "A", "value": 1},
                      {"category": "B", "value": 2}]}
        ]
        self.assertTrue(CHART.chart_data_matches_records(option, records))


if __name__ == "__main__":
    unittest.main()
