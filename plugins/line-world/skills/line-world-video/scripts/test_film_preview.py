# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Check the offline player, its shot clock and its links to both real renderers."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
import brief_film as studio
from video_chart import browser_path


class PreviewTests(unittest.TestCase):
    def test_preview_seeks_across_engines_offline_and_preserves_source_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            studio.create_kit(project, ["flujo", "mejora", "tendencia"])
            title = 'Ventas </script><script>window.unexpected=1</script>'
            source = project / "02-mejora.json"
            studio.write_json(source, dict(studio.read(source), title=title))
            with patch.object(studio, "from_brief", side_effect=AssertionError("Unexpected render")):
                result = studio.film(project / "film.json", project, preview=True)
                self.assertEqual(result["delivery"], "preview")
                self.assertFalse((project / "shots").exists())
                path = Path(result["preview"])
                self.assertEqual(path.read_text(encoding="utf-8").count("Permission to use, copy, modify, and/or distribute"), 1)
            with sync_playwright() as runtime:
                browser = runtime.chromium.launch(executable_path=browser_path())
                try:
                    page = browser.new_page(offline=True)
                    page.set_default_timeout(7000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.on("request", lambda req: errors.append(req.url) if req.url.startswith("http") else None)
                    page.goto(path.as_uri())
                    shots = result["shots"]
                    page.wait_for_selector('#stage[data-frame="0"]')
                    self.assertTrue(page.locator("#picture canvas").is_visible())
                    page.locator('#shots button[data-shot="1"]').click()
                    page.wait_for_selector('#stage[data-shot="1"][data-local-frame="0"]')
                    frame = page.frame_locator('#stage iframe[data-shot="1"]')
                    self.assertEqual(frame.locator("#asset-title").text_content(), title)
                    self.assertFalse(page.evaluate("Boolean(window.unexpected)"))
                    labels = frame.locator(".source-label")
                    self.assertEqual(labels.all_text_contents(), ["Registro", "Búsqueda", "Embalaje", "Despacho"])
                    self.assertGreaterEqual(float(labels.first.get_attribute("font-size")), 32)
                    page.keyboard.press("ArrowLeft")
                    page.wait_for_selector(f'#stage[data-frame="{shots[0]["end_frame"]-1}"][data-shot="0"]')
                    page.keyboard.press("End")
                    page.wait_for_selector(f'#stage[data-frame="{result["frames"]-1}"][data-shot="2"]')
                    self.assertTrue(page.frame_locator('#stage iframe[data-shot="2"]').locator("#stage").evaluate(
                        "e=>e.ownerDocument.defaultView.VIDEO_DATA.revealObservations"))
                    page.set_viewport_size({"width": 375, "height": 700})
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    self.assertTrue(page.locator("#error").is_hidden())
                    self.assertEqual(errors, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
