"""Measure the delivered lettering and geometry of data and technical diagrams."""
import json
import unittest

from playwright.sync_api import sync_playwright

from adapt_motion import adapt
from generate_motion import ROOT, audit_plan, launch, load, setup


KITS = ROOT.parent / "line-world-video" / "assets" / "kits"

# Inspect every painted line, including title fragments and numerical readouts
# absent from the input labels. Use native glyph metrics after canvas transforms.
TRACE = r"""async ({frames, name}) => {
  const g = MotionRecipe.canvas.getContext("2d");
  const fillText = g.fillText, arc = g.arc, roundRect = g.roundRect;
  const poses = [];
  let words, dots, cells;
  g.fillText = function(text,x,y,...args) {
    const t = this.getTransform(), m = this.measureText(text);
    const at = t.transformPoint({x,y});
    const a = t.transformPoint({x:x-m.actualBoundingBoxLeft,y:y-m.actualBoundingBoxAscent});
    const b = t.transformPoint({x:x+m.actualBoundingBoxRight,y:y+m.actualBoundingBoxDescent});
    const em = Number(this.font.match(/([\d.]+)px/)[1])*Math.hypot(t.c,t.d);
    words.push({text,x:at.x,y:at.y,l:a.x,t:a.y,r:b.x,b:b.y,em,color:this.fillStyle});
    return fillText.call(this,text,x,y,...args);
  };
  g.arc = function(x,y,r,...args) {
    const at = this.getTransform().transformPoint({x,y});
    dots.push({x:at.x,y:at.y});
    return arc.call(this,x,y,r,...args);
  };
  if (name==="field-packing") g.roundRect = function(x,y,w,h,...args) {
    if (w===h && w<=20) cells.push({x,y,w,color:this.fillStyle});
    return roundRect.call(this,x,y,w,h,...args);
  };
  try {
    for (const frame of frames) {
      words=[]; dots=[]; cells=[];
      await MotionRecipe.draw(frame);
      poses.push({words,dots,cells});
    }
    return poses;
  } finally {g.fillText=fillText; g.arc=arc; g.roundRect=roundRect;}
}"""


class ResponsiveDiagrams(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = sync_playwright().start()
        cls.browser = launch(cls.runtime, None)
        cls.page, cls.defaults, cls.transitions = setup(cls.browser)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def inspect(self, name, width, height, **changes):
        if name in ("rango", "trayectoria"):
            brief = json.loads((KITS / f"{name}.json").read_text(encoding="utf-8"))
            spec, _ = adapt(brief)
        else:
            props = dict(self.defaults[name], **changes)
            spec = dict(version=1, scenes=[dict(id="demo", artifact=name, props=props)])
        spec.update(width=width, height=height, fps=24)
        plan = load(self.page, spec, ROOT, self.defaults, self.transitions)
        audit_plan(self.page, plan)
        reveal = plan["scenes"][0]["reveal"]
        frames = [round(reveal * i / 16) for i in range(17)]
        poses = self.page.evaluate(TRACE, dict(name=name, frames=frames))
        title = spec["scenes"][0]["props"].get("title")
        for pose in poses:
            words = pose["words"]
            if title:
                self.assertTrue(" ".join(w["text"] for w in words).startswith(title))
            for i, item in enumerate(words):
                if width <= height:
                    self.assertGreaterEqual(item["em"] * min(1, 390/width), 14, item)
                self.assertGreaterEqual(min(item["l"], item["t"]), 0, item)
                self.assertLessEqual(item["r"], width, item)
                self.assertLessEqual(item["b"], height, item)
                for other in words[:i]:
                    dx = min(item["r"],other["r"]) - max(item["l"],other["l"])
                    dy = min(item["b"],other["b"]) - max(item["t"],other["t"])
                    self.assertLessEqual(min(dx,dy), 0, (item, other))
        return poses

    def test_kits_keep_their_final_values_and_common_vertical_scale(self):
        for width, height in [(320,568), (360,640), (512,512)]:
            with self.subTest(size=(width,height)):
                steps = self.inspect("rango", width, height)
                final = steps[-1]["words"]
                self.assertEqual(final[-2]["text"], "Aviso final")
                self.assertEqual(final[-1]["text"], "25 – 30 min")
                self.assertEqual(final[-1]["color"], "#9e1b32")
                self.assertGreater(final[-1]["y"] - final[0]["y"], .75*height)
                poses = self.inspect("trayectoria", width, height)
                distances = [b["y"] - a["y"] for a, b in (pose["dots"] for pose in poses)]
                self.assertGreater(min(distances), .28*height)
                self.assertAlmostEqual(max(distances), min(distances), places=4)
                text = [v["text"] for v in poses[-1]["words"]]
                self.assertIn("y = 2 m", text)
                self.assertIn("t = 7 s", text)

    def test_geometry_and_handoffs_keep_legible_labels(self):
        for name in ("object-route", "contact-transfer", "rigid-rearrangement", "pivot-rotation"):
            for width, height in [(320,568), (512,512)]:
                with self.subTest(name=name, size=(width,height)):
                    self.inspect(name, width, height)

    def test_technical_diagrams_keep_every_label(self):
        for name in ("field-packing", "layer-preview", "isometric-layers", "module-transfer",
                     "shared-host", "pass-strip", "import-footprint", "vertex-remap",
                     "command-lanes", "split-clock"):
            for width, height in [(320,568), (512,512)]:
                with self.subTest(name=name, size=(width,height)):
                    poses = self.inspect(name, width, height)
                    final = " ".join(w["text"] for w in poses[-1]["words"])
                    for label in self.defaults[name]["labels"]:
                        self.assertIn(label, final)
                    if name == "command-lanes":
                        painted = {w["text"] for pose in poses for w in pose["words"]}
                        commands = {"beginPass","viewport","pipeline","bind","draw","end","PBR","toon"}
                        self.assertFalse(commands - painted)
                    if name == "vertex-remap":
                        self.assertIn("375", final)
                        self.assertIn("2 × 14 × 24 = 672", final)
                        self.assertEqual(len(poses[-1]["dots"]), 375)

    def test_custom_counts_and_selected_module_survive_reflow(self):
        footprint = dict(total=10, unit="kB", groups=[[1,3,4], [1,4], [7]])
        poses = self.inspect("import-footprint", 320, 568, footprint=footprint)
        final = [w["text"] for w in poses[-1]["words"]]
        self.assertEqual(final[0], "10 kB")
        self.assertEqual([s for s in final if s.isdigit()], ["3","2","1","6","2","2"])
        poses = self.inspect("module-transfer", 512, 512, highlightIndex=4,
                             inputs=["Medida"], outputs=["Vista","Bordes","Plano"])
        chosen = self.defaults["module-transfer"]["labels"][4]
        def selected(pose):
            return next(w for w in pose["words"] if w["text"] == chosen)
        self.assertGreater(selected(poses[0])["x"], selected(poses[-1])["x"])
        self.assertGreater(selected(poses[0])["y"], selected(poses[-1])["y"])
        final = {w["text"] for w in poses[-1]["words"]}
        self.assertTrue({"Medida","Vista","Bordes","Plano"} <= final)

    def test_byte_copies_leave_other_markers_and_padding_intact(self):
        poses = self.inspect("field-packing", 320, 568)
        for pose in poses:
            markers = pose["cells"][:4]
            for cell in pose["cells"][4:]:
                for marker in markers:
                    if cell["color"] == marker["color"]:
                        continue
                    dx = min(cell["x"]+cell["w"],marker["x"]+marker["w"]) - max(cell["x"],marker["x"])
                    dy = min(cell["y"]+cell["w"],marker["y"]+marker["w"]) - max(cell["y"],marker["y"])
                    self.assertLessEqual(min(dx,dy), 0)
        final = poses[-1]["cells"]
        def position(cell):
            return round(cell["x"], 6), round(cell["y"], 6)
        slots = [position(c) for c in final[4:52]]
        self.assertEqual(len(set(slots)), 48)
        indices = [slots.index(position(c)) for c in final[52:]]
        self.assertEqual(indices, [*range(28), *range(32,44)])
        self.assertEqual([c["color"] for c in final[52:64]], ["#9e1b32"]*12)

    def test_expanding_intervals_restore_the_original_extent(self):
        kind = "interval-refinement"
        steps = list(reversed(self.defaults[kind]["intervals"]))
        poses = self.inspect(kind, 320, 568, intervals=steps)
        self.assertEqual(poses[0]["words"][-2]["text"], steps[0]["label"])
        self.assertEqual(poses[-1]["words"][-2]["text"], steps[-1]["label"])

    def test_wide_layout_keeps_the_original_title_and_horizontal_projection(self):
        steps = self.inspect("rango", 960, 540)
        title = steps[-1]["words"][0]
        self.assertEqual((title["x"], title["y"], title["em"]), (66, 62, 31))
        for pose in self.inspect("trayectoria", 960, 540):
            spatial, temporal = pose["dots"]
            self.assertLess(spatial["x"], temporal["x"])
            self.assertAlmostEqual(spatial["y"], temporal["y"])


if __name__ == "__main__":
    unittest.main()
