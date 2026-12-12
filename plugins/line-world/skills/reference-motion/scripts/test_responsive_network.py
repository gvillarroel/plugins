"""Exercise the same visual contracts in desktop, square and very tall film frames."""
import json
import unittest

from playwright.sync_api import sync_playwright

from adapt_motion import adapt
from generate_motion import ROOT, audit_plan, launch, load, setup
from test_responsive_render import TRACE


KITS = ROOT.parent / "line-world-video" / "assets" / "kits"


class NetworkFrames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = sync_playwright().start()
        cls.browser = launch(cls.runtime, None)
        cls.page, cls.defaults, cls.transitions = setup(cls.browser)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def draw(self, name, width, height, **kwargs):
        request = json.loads((KITS / (name + ".json")).read_text(encoding="utf-8"))
        recipe, _ = adapt(dict(request, width=width, height=height, fps=25, **kwargs))
        plan = load(self.page, recipe, ROOT, self.defaults, self.transitions)
        audit_plan(self.page, plan)
        frame = plan["frames"] - 1
        last = self.page.evaluate(TRACE, frame)
        self.page.evaluate(TRACE, frame // 3)
        self.assertEqual(last, self.page.evaluate(TRACE, frame))
        return last

    def test_tall_and_square_frames_keep_labels_readable(self):
        for width, height in ((320, 320), (390, 844), (360, 800), (332, 806), (320, 800)):
            for name in ("entradas", "estados", "evento", "flujo", "grupos", "jerarquia", "mensajes"):
                with self.subTest(kit=name, width=width, height=height):
                    last = self.draw(name, width, height)
                    self.assertGreaterEqual(len(last["words"]), 3)
                    for word in last["words"]:
                        self.assertGreaterEqual(word["size"] + 0.01, height / 50)
                        self.assertTrue(0 < word["x"] < width and 0 < word["y"] < height)

    def test_focus_stays_with_the_named_node(self):
        for width, height in ((360, 800), (540, 540), (1280, 720)):
            with self.subTest(width=width):
                result = self.draw("jerarquia", width, height, focus="Router")
                words = result["words"]
                router, = (item for item in words if item["label"] == "Router")
                self.assertEqual(router["ink"], "#ffffff")
                self.assertLess(router["y"], min(w["y"] for w in words if w is not router))
                rgb = self.page.evaluate("""({x,y,size}) => Array.from(
                  MotionRecipe.canvas.getContext('2d').getImageData(x, y - size * .76, 1, 1).data
                ).slice(0,3)""", router)
                self.assertEqual(rgb, [158, 27, 50])


if __name__ == "__main__":
    unittest.main()
