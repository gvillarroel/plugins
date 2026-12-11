#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Regression cases for connected flow identity and mixed-chart wire boundaries."""
import copy
import unittest

from check_connected_spec import validate


class ConnectedRecipes(unittest.TestCase):
    def test_exact_label_flow(self):
        spec = {"preset": "sankey", "data": {"nodes": ["Queue", "Worker"], "links": [["Queue", "Worker", 9]]}}
        self.assertEqual(validate(spec), [])
        for endpoints in [[0, 1, 9], ["Queue", "Missing", 9], ["Queue", "Worker", -1], ["Queue", "Worker", True]]:
            changed = copy.deepcopy(spec)
            changed["data"]["links"] = [endpoints]
            self.assertTrue(validate(changed), endpoints)

    def test_real_mark_component_separation(self):
        spec = {"version": 1, "factory": "chart", "marks": [{"kind": "line", "args": [[0, 1], [4, 9]]}], "components": [{"kind": "legend", "kwargs": {"loc": "lower right"}}]}
        self.assertEqual(validate(spec), [])
        changed = copy.deepcopy(spec)
        changed["components"] = [{"type": "legend"}]
        self.assertTrue(validate(changed))
        changed["components"] = [{"kind": "line", "args": [[0, 1], [8, 8]]}]
        self.assertTrue(validate(changed))

    def test_paired_values_and_finite_boundaries(self):
        for x, y in [([0, 1], [9]), ([0, 1], [True, 9]), ([0, 1], [float("inf"), 9])]:
            self.assertTrue(validate({"preset": "line", "data": {"x": x, "y": y}}))
        self.assertEqual(validate({"preset": "line", "data": {"x": [0, 1], "y": [4, 9]}}), [])

    def test_preset_cannot_hide_a_mixed_chart(self):
        self.assertTrue(validate({"preset": "line", "data": {"x": [0, 1], "y": [4, 9]}, "components": [{"type": "line"}]}))

    def test_wire_limits_and_malformed_arrays_return_findings(self):
        line = {"preset": "line", "description": "Measured samples", "data": {"x": [1], "y": [1e16]}}
        self.assertEqual(validate(line), [])
        for fields in [{"width": 640.5}, {"title": "x" * 161}, {"data": None},
                       {"data": {"x": [1], "y": [1], "ignored": []}},
                       {"data": {"x": [1], "y": [10**500]}}]:
            self.assertTrue(validate(line | fields))
        for nodes in ("AB", ["A", "B", " "], ["A", "B", "B"]):
            self.assertTrue(validate({"preset": "sankey", "data": {"nodes": nodes, "links": [["A", "B", 1]]}}))

    def test_malformed_cartesian_descriptors_return_findings(self):
        mark = {"kind": "scatter", "args": [[1], [3]]}
        chart = {"version": 1, "factory": "chart", "marks": [mark]}
        for fields in [{"version": True}, {"marks": None}, {"marks": [mark] * 33},
                       {"marks": [mark | {"kwargs": []}]}, {"components": [{"kind": []}]},
                       {"components": [{"kind": "x_axis", "label": "Outside kwargs"}]}]:
            self.assertTrue(validate(chart | fields))


if __name__ == "__main__":
    unittest.main()
