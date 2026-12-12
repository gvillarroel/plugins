"""Exercise the editorial inserts with real Canvas glyphs and long Spanish copy."""
import math
import unittest

from playwright.sync_api import sync_playwright

from generate_motion import launch, setup
from test_motion_legibility import TRACE


SIZES = ((1280, 720), (390, 844))
SAMPLES = {
    "metric-callout": {"value": "−38,6 %", "label": "Tiempo medio de búsqueda por pedido",
                       "detail": "Antes y después de ordenar los estantes"},
    "type-title": {"title": "Cómo se propaga un cambio en los datos de un sistema distribuido",
                   "detail": "Seguimiento de una actualización desde el origen hasta el lector"},
    "numbered-step": {"number": "104", "title": "Verificar las existencias antes de preparar el pedido"},
    "keypoint-list": {"items": ["Identificar dónde se acumulan los pedidos",
                                "Comparar los tiempos antes y después del cambio",
                                "Verificar que disminuyó la espera sin trasladarla a otra etapa"]},
    "speaker-id": {"title": "Alejandra Vergara\nCifuentes",
                   "detail": "Investigación de operaciones y experiencia de clientes"},
    "question-card": {"title": "¿Qué ocurre cuando llegan más pedidos de los que podemos procesar?"},
    "caption-overlay": {"title": "El siguiente tramo se habilita cuando la vía queda disponible."},
    "editorial-split": {"title": "Cómo funciona el sistema de control de accesos",
                        "detail": "Recepción y validación de pasajeros"},
}


class EditorialArtifacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        browser = launch(runtime, None)
        cls.addClassCleanup(browser.close)
        cls.page, _, _ = setup(browser)

    def trace(self, kind, size, frames=(192,), props=None):
        return self.page.evaluate(TRACE, {"kind": kind, "props": props or SAMPLES[kind],
                                          "width": size[0], "height": size[1], "frames": frames, "fps": 24})

    def test_every_word_survives_and_rows_do_not_collide(self):
        for kind, props in SAMPLES.items():
            for size in SIZES:
                with self.subTest(kind=kind, size=size):
                    settled, _, sought = self.trace(kind, size, (192, 7, 192))
                    self.assertEqual(settled, sought)
                    labels = settled["labels"]
                    source = props.get("items", list(props.values()))
                    self.assertEqual(" ".join(row["text"] for row in labels).split(), " ".join(source).split())
                    for index, row in enumerate(labels):
                        self.assertGreaterEqual(row["mobileInk"], 13 if size[0] == 390 else 6)
                        self.assertGreater(row["x"], 0)
                        self.assertLess(row["inkRight"], size[0])
                        self.assertGreater(row["y"], 0)
                        self.assertLess(row["bottom"], size[1])
                        for prev in labels[:index]:
                            self.assertTrue(prev["bottom"] < row["y"] or prev["inkRight"] < row["x"],
                                            (prev["text"], row["text"]))

    def test_three_digit_step_number_fits_inside_ring(self):
        for size in SIZES:
            frame, = self.trace("numbered-step", size)
            x, y, radius = frame["circles"][0]
            number, *rows = frame["labels"]
            for edge in (number["x"], number["inkRight"]):
                for baseline in (number["y"], number["bottom"]):
                    self.assertLess(math.hypot(edge-x, baseline-y), radius*.95)
            self.assertGreater(min(row["x"] for row in rows), x+radius)

    def test_list_entries_keep_their_cues_and_first_line_anchors(self):
        props = {"items": ["Origen", {"text": "Verificar el estado del paquete", "accent": True}],
                 "starts": [0, 2]}
        before, after = self.trace("keypoint-list", (390, 844), (47, 72), props)
        self.assertEqual(before["labels"], after["labels"][:1])
        self.assertGreater(len(after["labels"]), 2)
        self.assertLess(abs(after["circles"][1][1] - after["labels"][1]["y"]), 18)

    def test_wrapped_video_titles_are_measured_on_every_reading_frame(self):
        # Use the built-in background to exercise the video audit without a decoder.
        props = SAMPLES["question-card"]
        reading = self.page.evaluate("""async props=>{
          const scene={id:"question",artifact:"question-card",props,start:0,end:96,
                       bridge:0,reveal:24,video_assets:["fixture"]};
          await MotionRecipe.load({scenes:[scene],width:390,height:844,fps:24,frames:96},{});
          return MotionRecipe.reading(0);
        }""", props)
        self.assertEqual(len(reading["frames"]), 5)
        self.assertGreater(len(reading["labels"]), 1)
        self.assertEqual(" ".join(reading["labels"]), props["title"])
        self.assertEqual(reading["labels"].keys(), reading["hold_label_positions"].keys())

    def test_seeking_reuses_layout_until_the_canvas_changes(self):
        counts = self.page.evaluate("""props=>{
          const canvas=document.createElement("canvas"), ctx=canvas.getContext("2d");
          canvas.width=1280;canvas.height=720;
          const measure=ctx.measureText.bind(ctx);
          let calls=0;
          ctx.measureText=value=>{calls++;return measure(value);};
          function sample(time) {
            calls=0;
            LineWorldMotion.artifact(ctx,"type-title",time,props);
            return calls;
          }
          const first=sample(1), replay=sample(.27);
          canvas.width=390;canvas.height=844;
          return [first,replay,sample(.6),sample(1)];
        }""", SAMPLES["type-title"])
        self.assertGreater(counts[0], 0)
        self.assertEqual(counts[1], 0)
        self.assertGreater(counts[2], 0)
        self.assertEqual(counts[3], 0)


if __name__ == "__main__":
    unittest.main()
