# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.61.0", "Pillow>=10,<13"]
# ///
"""Exercise technical inserts with custom content, non-linear seeking and real Canvas metrics."""
import unittest

from playwright.sync_api import sync_playwright

from generate_motion import launch, setup


class TechnicalArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        browser = launch(runtime, None)
        cls.addClassCleanup(browser.close)
        cls.page, cls.defaults, _ = setup(browser)
        cls.addClassCleanup(cls.page.close)

    def frames(self, kind, times, **overrides):
        props = {**self.defaults[kind], **overrides}
        return self.page.evaluate("""([kind, times, props]) => {
            const canvas = document.createElement("canvas");
            canvas.width = 960; canvas.height = 540;
            const g = canvas.getContext("2d");
            const text = g.fillText.bind(g), rect = g.roundRect.bind(g);
            const end = g.lineTo.bind(g);
            let words, boxes, ends;
            g.lineTo = (x,y) => {
                ends.push({x,y});
                end(x,y);
            };
            g.fillText = (value,x,y) => {
                const m = g.measureText(value), v = g.getTransform().transformPoint({x,y});
                words.push({value,x:v.x,y:v.y,left:v.x-m.actualBoundingBoxLeft,
                    right:v.x+m.actualBoundingBoxRight,width:m.width,
                    height:m.actualBoundingBoxAscent+m.actualBoundingBoxDescent});
                text(value,x,y);
            };
            g.roundRect = (x,y,w,h,r) => {
                boxes.push({x,y,w,h,color:g.fillStyle});
                rect(x,y,w,h,r);
            };
            return times.map(t => {
                words = []; boxes = []; ends = [];
                LineWorldPresets.drawArtifact(g,kind,t*props.duration,props,{mode:"solid"});
                return {words,boxes,ends};
            });
        }""", [kind, times, props])

    def test_module_clears_other_rows_before_turning(self):
        kind = "module-transfer"
        for focus in range(len(self.defaults[kind]["labels"])):
            frames = self.frames(kind, [i/100 for i in range(15, 54)], highlightIndex=focus)
            origin, = [b for b in frames[0]["boxes"] if b["color"] == "#9e1b32"]
            for frame in frames:
                active, = [b for b in frame["boxes"] if b["color"] == "#9e1b32"]
                for b in frame["boxes"]:
                    if b["w"] == active["w"] and b["y"] != origin["y"] and b != active:
                        self.assertTrue(active["x"] + active["w"] <= b["x"]
                                        or active["y"] + active["h"] <= b["y"]
                                        or b["y"] + b["h"] <= active["y"])

    def test_two_line_ports_preserve_words_and_column_gutter(self):
        frame, = self.frames("module-transfer", [1],
                             inputs=["Tiempo de respuesta", "Código postal", "País"],
                             outputs=["Dirección de entrega", "Importe final"])
        for start, end, text in [(68, 242, "Tiempo de respuesta Código postal País"),
                                 (266, 440, "Dirección de entrega Importe final")]:
            words = [w for w in frame["words"] if w["x"] == start and w["y"] > 220]
            self.assertEqual(" ".join(w["value"] for w in words), text)
            self.assertTrue(all(w["right"] <= end+1 and w["height"] >= 13 for w in words))
            self.assertTrue(all(b["y"]-a["y"] > (a["height"]+b["height"])/2
                                for a, b in zip(words, words[1:])))

    def test_host_uses_only_the_supplied_entities(self):
        labels = ["Aplicación móvil", "Servicio central", "Portal de empresas"]
        for frame in self.frames("shared-host", [.21, .51, .72, .85, 1, .72], labels=labels):
            text = " ".join(w["value"] for w in frame["words"])
            self.assertIn(labels[1], text)
            self.assertCountEqual(text.split(), " ".join(s for s in labels if s in text).split())
        self.assertIn(labels[0], text)
        self.assertIn(labels[2], text)

    def test_connections_reach_both_adapters_during_collapse(self):
        labels = ["Portal de empresas", "Servicio de acceso", "Aplicación móvil"]
        for frame in self.frames("shared-host", [i/100 for i in range(73, 98)], labels=labels):
            adapters = [b for b in frame["boxes"] if b["color"] == "#e7e7e7"]
            self.assertEqual(len(adapters), 2)
            for card in adapters:
                self.assertTrue(any(card["x"]-.01 <= point["x"] <= card["x"]+card["w"]+.01
                                    and card["y"] <= point["y"] <= card["y"]+card["h"]
                                    for point in frame["ends"]))

    def test_footprint_summary_counts_each_cell_once(self):
        for n, groups, counts in [(12, [[0,1,2,3], [2,3,4], []], [7,3,2]),
                                  (1, [[0], [0], [0]], [0,0,1]),
                                  (240, [[], [], [239]], [239,1,0])]:
            data = dict(total=n, unit="pedidos", groups=groups)
            frames = self.frames("import-footprint", [.52, .74, 1, .52], footprint=data)
            self.assertEqual(frames[0], frames[-1])
            for frame, group in zip(frames, groups):
                self.assertEqual(sum(b["color"] == "#9e1b32" and b["w"] == b["h"]
                                     for b in frame["boxes"]), len(group))
                text = [w["value"] for w in frame["words"]]
                self.assertIn(f"{n} pedidos", text)
                self.assertNotRegex(" ".join(text), "gzip|GPU|import ")
                self.assertEqual(text[-6::2], list(map(str, counts)))

    def test_slab_preserves_face_size_during_transfer(self):
        labels = ["Red", "Instancias", "Contenedores", "Aplicaciones", "Observabilidad"]
        frames = self.frames("isometric-layers", [.38, .57, .7, 1], labels=labels)
        active = [next(w for w in f["words"] if w["value"] == labels[-1]) for f in frames]
        self.assertGreater(active[-1]["x"] - active[0]["x"], 400)
        for word in active:
            self.assertAlmostEqual(word["width"], active[0]["width"])
            self.assertGreaterEqual(word["height"], 15)


if __name__ == "__main__":
    unittest.main()
