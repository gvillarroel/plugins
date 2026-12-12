#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Check real comparison kits on short, portrait and ultrawide canvases."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from playwright.sync_api import sync_playwright

import video_chart

SKILLS = video_chart.SKILL.parent
sys.path.insert(0, str(SKILLS / "reference-motion/scripts"))
from adapt_motion import adapt

KITS = SKILLS / "line-world-video/assets/kits"
CHARTS = ("conjunto", "mejora", "tasas", "carga")
SIZES = ((320, 320), (540, 676), (768, 1024), (844, 390),
         (1080, 1350), (1080, 2340), (2560, 1080))


class CompactComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        cls.browser = runtime.chromium.launch(executable_path=video_chart.browser_path(), args=["--disable-gpu"])
        cls.addClassCleanup(cls.browser.close)
        cls.layout = Path(__file__).with_name("video_chart_audit.js").read_text(encoding="utf-8")
        cls.motion = Path(__file__).with_name("video_chart_motion_audit.js").read_text(encoding="utf-8")

    def test_kits_keep_complete_equations_labels_and_common_scales(self):
        page = self.browser.new_page(offline=True)
        self.addCleanup(page.close)
        for kit in CHARTS:
            for locale, titled in (("es-ES", True), ("en-US", True), ("en-US", False), ("es-ES", False)):
                request = json.loads((KITS / (kit + ".json")).read_text(encoding="utf-8"))
                if not titled:
                    request.pop("title", None)
                # An explicit locale also routes the simple category kit through D3.
                _, report = adapt(dict(request, locale=locale))
                data = video_chart.check_data(report["d3_chart"])
                with TemporaryDirectory() as directory:
                    root = Path(directory)
                    video_chart.build_project(root, data)
                    page.goto((root / "scene.html").as_uri())
                    page.evaluate("document.fonts.ready")
                    for width, height in SIZES:
                        with self.subTest(kit=kit, locale=locale, title=titled, size=(width, height)):
                            page.set_viewport_size({"width": width, "height": height})
                            page.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
                            page.evaluate("renderAt(VIDEO_DATA.duration)")
                            checked = page.evaluate(self.layout)
                            for key in ("outside", "overlaps", "markOverlaps"):
                                self.assertEqual(checked[key], [], key)
                            self.assertGreaterEqual(checked["minFontPx"], 12)
                            self.assertEqual([k for k, v in checked.items() if v is False], [])
                            self.assertEqual(checked["values"], [r["value"] for r in data["records"]])
                            self.assertEqual(page.locator(".chart-title").count(), int(titled))
                            if width == 320:
                                state = page.locator("#stage").inner_html()
                                motion = page.evaluate(self.motion, data["duration"])
                                self.assertTrue(motion["ok"], motion["issues"])
                                page.evaluate("renderAt(0);renderAt(VIDEO_DATA.duration)")
                                self.assertEqual(page.locator("#stage").inner_html(), state)
                                if kit == "conjunto":
                                    self.assertTrue(page.locator(".pooled-result .expression").is_visible())
                                    a = page.locator(".pooled-numerator").bounding_box()
                                    b = page.locator(".pooled-denominator").bounding_box()
                                    self.assertAlmostEqual(a["y"], b["y"], places=2)
                                    self.assertLess(a["x"] + a["width"], b["x"])


if __name__ == "__main__":
    unittest.main()
