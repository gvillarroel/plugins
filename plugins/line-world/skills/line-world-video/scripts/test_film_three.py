"""Preview and export a model followed by a chart. Both must share the same frame clock."""
import unittest
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright
import brief_film as studio
from video_chart import browser_path


class SceneIntegration(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.model=dict(three=dict(scene="processor",labels=["Disipador","Procesador","Placa base"]),totalDuration=2.2)
        self.chart=dict(intent="compare-categories",unit="min",locale="es-ES",totalDuration=2.4,
                        rows=[dict(category="Inicio",value=10),dict(category="Fin",value=8)])
        self.spec=dict(width=360,height=640,fps=25,shots=[self.model,self.chart])
        self.manifest=self.root/"film.json"
        studio.write_json(self.manifest,self.spec)

    def test_planning_validates_viewport_label_order_and_fallback_palette(self):
        shot=studio.prepare(self.manifest,{},self.model)
        self.assertEqual(shot["three"]["paletteDecision"]["selected"],"colorset1")
        other=studio.prepare(self.manifest,{},dict(three=dict(scene="conveyor")))
        self.assertEqual(other["three"]["paletteDecision"]["selected"],"colorset2")
        self.assertEqual(other["three"]["spec"]["labels"],[])
        for extra in [{"width":320,"height":568},{"fps":29},{"colorset":"pastel"},{"totalDuration":.5},
                      {"clip":"conflicting.mp4"},{"three":{"scene":"other"}},{"three":{"scene":"processor","labels":["Uno"]}}]:
            with self.subTest(extra=extra), self.assertRaises((ValueError,FileNotFoundError)):
                studio.prepare(self.manifest,{},dict(self.model,**extra))
        self.assertFalse((self.root/"shots").exists())

    def test_model_and_chart_seek_offline_and_reuse_both_engines(self):
        preview=studio.film(self.manifest,self.root,preview=True)
        self.assertEqual(preview["frames"],115)
        errors=[]
        with sync_playwright() as runtime:
            browser=runtime.chromium.launch(executable_path=browser_path())
            try:
                page=browser.new_page(offline=True,viewport={"width":760,"height":840})
                page.set_default_timeout(12000)
                page.on("pageerror",lambda exc:errors.append(str(exc)))
                page.on("request",lambda r:errors.append(r.url) if r.url.startswith("http") else None)
                page.goto(Path(preview["preview"]).as_uri())
                page.wait_for_selector('#stage[data-frame="0"]')
                for width,height in [(760,840),(375,700),(320,568),(1366,800)]:
                    page.set_viewport_size(dict(width=width,height=height))
                    page.locator('#shots button[data-shot="1"]').click()
                    page.wait_for_selector('#stage[data-shot="1"][data-local-frame="0"]')
                    page.keyboard.press("ArrowLeft")
                    page.wait_for_selector('#stage[data-shot="0"][data-local-frame="54"]')
                    box=page.locator("#stage").bounding_box()
                    self.assertAlmostEqual(box["width"]/box["height"],360/640,places=3)
                    self.assertGreaterEqual(box["y"],0)
                    self.assertLessEqual(box["y"]+box["height"],height)
                    self.assertEqual(page.frame_locator('#stage iframe[data-shot="0"]').locator("canvas").evaluate(
                        "e=>e.ownerDocument.defaultView.shot.clock.frames"),55)
                    self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
                self.assertTrue(page.locator("#error").is_hidden())
                self.assertEqual(errors,[])
            finally:
                browser.close()
        final=studio.film(self.manifest,self.root)
        self.assertEqual(final["frames"],115)
        folder=self.root/"shots"/final["shots"][0]["picture"]
        self.assertTrue((folder/"scene.html").is_file())
        self.assertEqual(studio.read(folder/"scene.json")["labels"],self.model["three"]["labels"])
        self.assertTrue(studio.film(self.manifest,self.root)["reused_film"])
        self.chart["rows"][1]["value"]=7
        studio.write_json(self.manifest,self.spec)
        self.assertEqual(studio.film(self.manifest,self.root,plan_only=True)["renders"],1)


if __name__=="__main__":
    unittest.main()
