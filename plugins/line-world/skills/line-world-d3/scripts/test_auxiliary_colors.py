# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.52.0"]
# ///
"""Exercise the supplemental offline D3 producers with the video palette."""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest

from playwright.sync_api import sync_playwright
import build_contract_artifact as contract
import build_category_grid as grid
import build_direct_line as line
from colorset_adapter import CONTRACT


class AuxiliaryColors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = cls.enterClassContext(sync_playwright())
        options = {} if Path(runtime.chromium.executable_path).is_file() else {"channel": "msedge"}
        if configured := os.environ.get("LINE_WORLD_BROWSER"):
            options = {"executable_path": configured}
        cls.browser = runtime.chromium.launch(**options)
        cls.addClassCleanup(cls.browser.close)

    def load(self, html, expected):
        page = self.browser.new_page(offline=True)
        self.addCleanup(page.close)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.set_content(html)
        self.assertFalse(errors)
        self.assertEqual(page.locator("svg").get_attribute("data-colorset"), expected)
        return page

    def test_series_and_pins(self):
        self.assertEqual(CONTRACT.name, "video-colors.json")
        for n, mode, expected in [(2, "auto", "colorset1"), (3, "auto", "colorset2"),
                                  (3, "colorset1", "colorset1"), (2, "colorset2", "colorset2")]:
            args = SimpleNamespace(id="chart", title="Test", description="Test", unit="Days",
                                   width=720, height=420, colorset=mode)
            data = dict(categories=list("ABCDE"), emphasis="s1", series=[
                dict(id=f"s{i}", label=f"Series {i}", values=[i, 2, 1, 3, i]) for i in range(n)])
            page = self.load(line.build(args, data), expected)
            fills = page.locator(".series-line").evaluate_all("ns => ns.map(n=>n.getAttribute('stroke'))")
            self.assertEqual(fills[1], "#9e1b32")
            if mode == "colorset1":
                self.assertEqual(fills, ["#1c1c1c","#9e1b32","#e7e7e7"])
                self.assertEqual(page.locator(".contrast-edge").count(), 2)
            if mode == "auto":
                self.assertEqual("#007298" in fills, n == 3)

    def test_grid_and_flow(self):
        self.load(grid.build_document(["A", "B", "C"]), "colorset2")
        args = contract.make_parser().parse_args([
            "--kind", "flow", "--output", "test.html", "--decision-output", "decision.json",
            "--title", "Workflow", "--description", "Test", "--route", "diagram",
            "--pattern-id", "test", "--svg-id", "chart", "--reason", "Test",
            "--flow-node", "A", "--flow-node", "B", "--flow-node", "C", "--link", "A->B",
            "--link", "B->C", "--link-value", "3", "--link-value", "4"])
        html, report = contract.build(args)
        self.assertEqual(report["colorset"], "colorset2")
        page = self.load(html, "colorset2")
        self.assertEqual(page.locator("#d3-solid-style").count(), 1)


if __name__ == "__main__":
    unittest.main()
