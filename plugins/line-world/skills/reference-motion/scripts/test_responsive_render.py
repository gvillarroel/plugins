"""Inspect native sequence and comparison layouts through the actual export canvas."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from generate_motion import ROOT, audit_plan, launch, load, main, setup
from relationship_layout import network


NAMES = ["Registro", "Control de calidad", "Pedidos listos", "Entrega", "Devoluciones"]


def recipe(width, height, fps, kind, props):
    return dict(version=1, width=width, height=height, fps=fps,
                scenes=[dict(id="pedido", artifact=kind, props=props)])


def sequence(count, title=None):
    steps = NAMES[:count]
    return network(list(zip(steps, steps[1:])), "sequence", 2, title=title)


TRACE = r"""async frame => {
  const ctx=MotionRecipe.canvas.getContext("2d"), words=[], bars=[];
  const text=ctx.fillText, rect=ctx.fillRect;
  ctx.fillText=function(label,x,y,...args) {
    const matrix=this.getTransform(), point=matrix.transformPoint({x,y});
    const size=Number(this.font.match(/([\d.]+)px/)[1])*Math.hypot(matrix.c,matrix.d);
    words.push({label,x:point.x,y:point.y,size,ink:this.fillStyle});
    return text.call(this,label,x,y,...args);
  };
  ctx.fillRect=function(x,y,w,h) {
    if(w>2 && h>2 && this.fillStyle!=="#ffffff") bars.push({x,y,w,h,ink:this.fillStyle});
    return rect.call(this,x,y,w,h);
  };
  try {await MotionRecipe.draw(frame);return {words,bars};}
  finally {ctx.fillText=text;ctx.fillRect=rect;}
}"""


class ResponsiveScenes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = sync_playwright().start()
        cls.browser = launch(cls.runtime, None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def setUp(self):
        self.page, self.defaults, self.transitions = setup(self.browser)
        self.addCleanup(self.page.close)

    def draw(self, spec):
        plan = load(self.page, spec, ROOT, self.defaults, self.transitions)
        checks = audit_plan(self.page, plan)
        return self.page.evaluate(TRACE, plan["frames"]-1), checks[0]["reading"]

    def test_sequence_uses_portrait_height_and_keeps_step_order(self):
        for w,h,fps,count in ((320,568,12,5),(360,640,60,4),(320,320,25,5)):
            with self.subTest(size=(w,h), fps=fps):
                title = "El recorrido de un pedido"
                spec = recipe(w, h, fps, "staged-network", sequence(count, title))
                result, _ = self.draw(spec)
                words = sorted(result["words"], key=lambda item:item["y"])
                self.assertEqual([item["label"] for item in words], [title, *NAMES[:count]])
                self.assertTrue(all(abs(item["x"]-w/2)<1 and item["size"]>=14 for item in words))
                self.assertGreater(words[-1]["y"]-words[0]["y"], .72*h)
                first = self.page.evaluate(TRACE, 0)["words"]
                self.assertEqual([item["label"] for item in first], [NAMES[0], title])
                self.assertEqual(first[0]["y"], words[1]["y"])

    def test_wide_sequence_and_authored_coordinates_are_preserved(self):
        props = sequence(4)
        # Use single-line labels so every traced baseline is the node center.
        for node,name in zip(props["nodes"],["Inicio","Control","Carga","Entrega"]):
            node["label"] = name
        for w,h in ((640,360),(480,480)):
            if w==h:
                props["edges"][0]["via"] = [[.28,.35]]
            with self.subTest(size=(w,h)):
                result,_ = self.draw(recipe(w,h,24,"staged-network",props))
                self.assertTrue(all(abs(item["y"]-h/2)<1 for item in result["words"]))
                self.assertGreater(result["words"][-1]["x"]-result["words"][0]["x"], .6*w)

    def test_signed_bars_share_zero_and_a_tie_cannot_steal_focus(self):
        data = dict(labels=NAMES, values=[-3,2,0,2,-1], title="Minutos por etapa",
                    unit="min", highlightIndex=1, focusHold=1.6, duration=.8)
        for w,h in ((320,568),(320,320),(568,320)):
            with self.subTest(size=(w,h)):
                result,reading = self.draw(recipe(w,h,30,"data-chart",data))
                bars = result["bars"]
                self.assertEqual(len(bars),4)
                self.assertAlmostEqual(bars[0]["x"]+bars[0]["w"], bars[1]["x"])
                self.assertAlmostEqual(bars[0]["w"]/bars[1]["w"], 1.5)
                self.assertEqual(bars[1]["ink"], "#9e1b32")
                self.assertEqual(self.page.evaluate(TRACE,0)["bars"], [bars[1]])
                numbers = [v for v in result["words"] if v["label"]=="2 min"]
                self.assertEqual(len(numbers),2)
                self.assertLess(reading["labels"]["2 min"]["y"], numbers[1]["y"])
                self.assertGreaterEqual(reading["labels"]["Control de calidad"]["mobileInkHeight"], 7.8)


class DeliveryFormat(unittest.TestCase):
    def test_cli_reports_actual_encoded_dimensions_clock_and_frames(self):
        for width,height,fps in ((320,568,12),(320,320,60)):
            with self.subTest(format=(width,height,fps)), tempfile.TemporaryDirectory() as directory:
                source = Path(directory)/"source.json"
                movie = Path(directory)/"movie.mp4"
                source.write_text(json.dumps(recipe(width,height,fps,"staged-network",sequence(4))),encoding="utf-8")
                with patch.object(sys,"argv",["generate_motion.py","render",str(source),str(movie)]):
                    with contextlib.redirect_stdout(io.StringIO()):
                        main()
                report = json.loads(movie.with_suffix(".qa.json").read_text(encoding="utf-8"))
                self.assertEqual((report["width"],report["height"],report["fps"]), (width,height,fps))
                self.assertEqual(report["frames"],report["decoded"]["frames"])
                self.assertEqual(report["frames"]/fps,report["duration_s"])


if __name__=="__main__":
    unittest.main()
