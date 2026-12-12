# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.61.0", "Pillow>=10,<13"]
# ///
"""Check the painted sequence, including type, handoffs and narrated emphasis."""
import unittest

from playwright.sync_api import sync_playwright

from adapt_motion import adapt
from generate_motion import ROOT, audit_plan, launch, load, setup


STEPS = ["Recepción del pedido", "Verificación de existencias", "Preparación del envío",
         "Control de calidad", "Entrega al cliente"]
TITLE = "¿Qué etapas sigue un pedido desde que llega al almacén hasta que se entrega al cliente?"


class FlowReadability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        browser = launch(runtime, None)
        cls.addClassCleanup(browser.close)
        cls.page, cls.defaults, cls.transitions = setup(browser)

    def setUp(self):
        self.recipe, report = adapt({
            "brief": "Etapas en orden", "title": TITLE, "intent": "relationships",
            "rows": [{"source": a, "target": b} for a, b in zip(STEPS, STEPS[1:])],
        })
        self.assertEqual(report["relation"], "sequence")
        self.props = self.recipe["scenes"][0]["props"]

    def painted(self, poses):
        return self.page.evaluate("""([props, poses]) => {
          const canvas = document.createElement("canvas");
          canvas.width = 960; canvas.height = 540;
          const g = canvas.getContext("2d");
          return poses.map(p => {
            const lines = [];
            g.fillText = (text, x, y) => lines.push({
              text, x, y, em: parseFloat(g.font.match(/[\\d.]+px/)[0]), color: g.fillStyle
            });
            LineWorldPresets.drawArtifact(g, "staged-network", p*props.duration, props, {mode:"solid"});
            return lines;
          });
        }""", [self.props, poses])

    def test_long_labels_and_title_survive_at_readable_size_without_reflow(self):
        plan = load(self.page, self.recipe, ROOT, self.defaults, self.transitions)
        audit_plan(self.page, plan)
        second = self.props["nodes"][1]
        active, final = self.painted([sum(second["active"]) / 2, 1])
        self.assertEqual(" ".join(line["text"] for line in final), " ".join([*STEPS, TITLE]))
        self.assertGreater(min(line["em"] for line in final), 17)
        self.assertEqual(len([line for line in final if line["y"] < 230]), 2)
        def geometry(frame):
            return [(line["text"], line["y"]) for line in frame if abs(line["x"] - 960*second["x"]) < 1]
        self.assertEqual(len(geometry(final)), 2)
        self.assertEqual(geometry(active), geometry(final))

    def test_one_step_or_one_token_has_focus_and_speech_can_point_back(self):
        steps = self.props["nodes"][:-1]
        poses = []
        for (left, right), edge in zip(zip(steps, steps[1:]), self.props["edges"]):
            self.assertEqual([left["active"][1], right["active"][0]], edge["token"])
            self.assertGreaterEqual(right["active"][0], right["enter"][1])
            poses.extend([sum(left["active"])/2, sum(edge["token"])/2])
        def focus(frame):
            return " ".join(line["text"] for line in frame if line["color"] == "#ffffff")
        samples = list(map(focus, self.painted([*poses, 1])))
        self.assertEqual(samples[::2], STEPS)
        self.assertEqual(samples[1::2], [""] * len(self.props["edges"]))
        self.props["poseFocus"] = [[steps[0]["id"], .90, .99]]
        self.assertEqual(list(map(focus, self.painted([.95, 1]))), [STEPS[0], STEPS[-1]])

    def test_wrapped_text_still_participates_in_overlap_audit(self):
        nodes = self.props["nodes"]
        nodes.append({**nodes[1], "id": "duplicate"})
        self.recipe["scenes"][0].pop("hold")
        plan = load(self.page, self.recipe, ROOT, self.defaults, self.transitions)
        with self.assertRaisesRegex(ValueError, "Textos superpuestos"):
            audit_plan(self.page, plan)

    def test_line_breaks_are_cached_until_the_node_changes(self):
        measures = self.page.evaluate("""props => {
          const g = document.createElement("canvas").getContext("2d");
          const measure = g.measureText.bind(g);
          const node = props.nodes[1];
          let count = 0;
          g.measureText = text => {
            if (text === node.label) count++;
            return measure(text);
          };
          return [1, .8, .5, 1].map((p, i) => {
            if (i === 2) node.label = "Comprobación del pago";
            LineWorldPresets.drawArtifact(g, "staged-network", p*props.duration, props);
            return count;
          });
        }""", self.props)
        self.assertEqual(measures, [1, 1, 2, 2])


if __name__ == "__main__":
    unittest.main()
