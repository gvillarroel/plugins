#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["xy==0.0.8"]
# ///
"""Check palette scope on real XY specs without timing-dependent assertions."""

import unittest
from importlib.util import find_spec
from unittest.mock import patch
from xml.etree import ElementTree as ET

import render


class PresetDataTests(unittest.TestCase):
    def test_only_omitting_data_selects_synthetic_defaults(self):
        self.assertEqual(render.normalize({"preset": "line"})["description"], "Synthetic example data")
        for name, data in [
            ("line", None), ("annotations", {"x": [], "y": []}),
            ("pie", {"labels": "AB", "values": [1, 2]}),
            ("sankey", {"nodes": ["A", "B", "A"], "links": [["A", "B", 1]]}),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                render.normalize({"preset": name, "data": data})


@unittest.skipUnless(find_spec("xy"), "Run with xy==0.0.8 for native chart checks")
class PaletteResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.helper = render.load_module("xy_test_colorsets", render.skill_path() / "scripts/xy_colorsets.py")

    def build(self, request):
        return render.build_chart(render.normalize(request), self.helper)

    def test_currency_and_token_like_data_labels_are_verbatim(self):
        labels = ["$10", "$primary"]
        requests = [
            {"preset": "bar", "data": {"categories": labels, "values": [2, 3]}},
            {"preset": "pie", "data": {"labels": labels, "values": [2, 3]}},
            {"preset": "donut", "data": {"labels": labels, "values": [2, 3]}},
            {"preset": "sankey", "data": {"nodes": labels, "links": [[*labels, 2]]}},
        ]
        for request in requests:
            with self.subTest(preset=request["preset"]):
                chart, source, _ = self.build(request)
                self.assertIn(repr(labels), source)
                text = "".join(ET.fromstring(chart.to_svg()).itertext())
                for label in labels:
                    self.assertIn(label, text)

    def test_literal_kwargs_and_color_tokens_are_distinct(self):
        for palette in ("colorset1", "colorset2"):
            chart, _, marks = self.build({
                "colorset": palette,
                "marks": [{"kind": "line", "kwargs": {"x": [1, 2], "y": [3, 4],
                           "name": "$ink", "color": "$series:1", "style": {"stroke": "$muted"}}}],
                "components": [{"kind": "y_axis", "kwargs": {"label": "$ per item"}}],
            })
            mark = marks[0]["kwargs"]
            self.assertEqual(mark["name"], "$ink")
            self.assertEqual(mark["color"], self.helper.categorical_colors(palette)[1])
            self.assertEqual(mark["style"]["stroke"], self.helper.load_palette(palette)["roles"]["muted"])
            self.assertIn("$ per item", chart.to_svg())
        with self.assertRaisesRegex(render.SpecError, "Unknown palette token"):
            self.build({"marks": [{"kind": "line", "args": [[0], [1]], "kwargs": {"color": "$typo"}}]})

    def test_palette_io_does_not_scale_with_samples(self):
        def reads(n):
            samples = list(range(n))
            with patch.object(self.helper, "load_palette", wraps=self.helper.load_palette) as loader:
                self.build({"preset": "line", "data": {"x": samples, "y": samples}})
                return loader.call_count
        self.assertEqual(reads(2), reads(80))


if __name__ == "__main__":
    unittest.main()
