"""Measure long editorial copy and real media rectangles on the delivery canvas."""
import unittest

from playwright.sync_api import sync_playwright

from generate_motion import ROOT, audit_plan, launch, load, setup
from test_editorial_artifacts import SAMPLES
from test_motion_legibility import COLLINS, JOHNSON, TRACE, portrait_region


SIZES = [(320, 568), (390, 844), (320, 320), (512, 512)]
COPY = {
    **SAMPLES,
    "cta-card": dict(title="Consulta el estado de tu pedido",
                     detail="Ingresa el número de seguimiento para ver la última actualización.",
                     cta="Abrir el historial de envíos"),
    "insight-band": dict(kicker="Atención al cliente",
                         title="La espera termina antes de confirmar la compra",
                         detail="Tiempo medido desde la llegada hasta la validación del pago"),
    "brand-slate": dict(title="Equipo de comunicación y experiencia de clientes"),
    "icon-card": dict(title="Seguimiento de los pedidos en preparación"),
    "corner-card": dict(title="Preguntas sobre las rutas de entrega de última milla"),
    "disc-endcard": dict(title="N", detail="Consulta el recorrido completo en el plano de la estación"),
    "circle-window": dict(title="Acceso al andén central de la estación"),
}
GUESTS = ["Alejandra Vergara Cifuentes", "Martina Fernández Astudillo", "Tomás Ríos Peña", "Álvaro Martínez Torres"]


class ResponsiveEditorial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        browser = launch(runtime, None)
        cls.addClassCleanup(browser.close)
        cls.page, cls.defaults, cls.transitions = setup(browser)

    def trace(self, name, size, props, frames):
        return self.page.evaluate(TRACE, dict(kind=name, props=props, frames=frames,
                                              width=size[0], height=size[1], fps=24))

    def audit(self, name, size, props):
        scene = dict(id="sample", artifact=name, props=props)
        spec = dict(version=1, width=size[0], height=size[1], fps=24, scenes=[scene])
        plan = load(self.page, spec, ROOT, self.defaults, self.transitions)
        audit_plan(self.page, plan)

    def assert_labels(self, labels, size):
        for i, row in enumerate(labels):
            self.assertGreaterEqual(min(row["x"], row["y"]), 0, row)
            self.assertLessEqual(row["inkRight"], size[0], row)
            self.assertLessEqual(row["bottom"], size[1], row)
            for other in labels[:i]:
                dx = min(row["inkRight"], other["inkRight"]) - max(row["x"], other["x"])
                dy = min(row["bottom"], other["bottom"]) - max(row["y"], other["y"])
                self.assertLessEqual(min(dx,dy), 0, (row, other))

    def test_every_word_survives_wrap_reveal_and_seek(self):
        for name, texts in COPY.items():
            props = {**self.defaults[name], **texts}
            if name == "metric-callout":
                props["media"] = "@platform"
            expected = " ".join(texts.get("items", texts.values())).split()
            for size in SIZES:
                with self.subTest(artifact=name, size=size):
                    self.audit(name, size, props)
                    poses = self.trace(name, size, props, [192, 5, 12, 18, 32, 64, 109, 118, 192])
                    self.assertEqual(poses[0], poses[-1])
                    for pose in poses:
                        self.assert_labels(pose["labels"], size)
                    labels = poses[-1]["labels"]
                    self.assertEqual(" ".join(row["text"] for row in labels).split(), expected)
                    self.assertGreaterEqual(min(row["mobileInk"] for row in labels), 11.5)

    def test_guest_names_stay_below_all_faces_in_two_and_four_way_interviews(self):
        for count in (2, 4):
            guests = [dict(name=name, media="@host-close" if i%2 == 0 else "@guest-close",
                           faceBox=COLLINS if i%2 == 0 else JOHNSON) for i, name in enumerate(GUESTS[:count])]
            for size in SIZES:
                with self.subTest(count=count, size=size):
                    props = dict(guests=guests)
                    self.audit("guest-grid", size, props)
                    frame, = self.trace("guest-grid", size, props, [80])
                    self.assert_labels(frame["labels"], size)
                    words = " ".join(row["text"] for row in frame["labels"]).split()
                    self.assertEqual(words, " ".join(GUESTS[:count]).split())
                    photos = frame["clips"][::2]
                    self.assertEqual(len(photos), count)
                    for photo, image, guest in zip(photos, frame["images"], guests):
                        left, top, width, height = photo
                        x, y, w, h = portrait_region(image, guest["faceBox"])
                        self.assertGreaterEqual(min(x-left, y-top, left+width-x-w, top+height-y-h), 0)
                        for row in frame["labels"]:
                            dx = min(row["inkRight"], left+width) - max(row["x"], left)
                            dy = min(row["bottom"], top+height) - max(row["y"], top)
                            self.assertLessEqual(min(dx,dy), 0)
                            self.assertGreaterEqual(row["mobileInk"], 11.5)
                    if count == 2 and size[1] > size[0]:
                        self.assertGreater(photos[1][1], photos[0][1]+photos[0][3])

    def test_slide_bounds_keep_every_corner_clear_of_the_camera(self):
        for size in SIZES:
            with self.subTest(size=size):
                props = dict(presenter=GUESTS[0], faceBox=COLLINS)
                intro, motion, named = self.trace("slide-pip", size, props, [16, 40, 70])
                self.assertEqual(" ".join(row["text"] for row in intro["labels"]), GUESTS[0])
                self.assertEqual(len(motion["images"]), 1)
                self.assertEqual(len(named["images"]), 2)
                slide, camera = named["clips"][-2:]
                for observed, expected in zip(named["images"][0]["box"], slide):
                    # Chrome stores the translated canvas origin at float32 precision.
                    self.assertAlmostEqual(observed, expected, delta=.0001)
                self.assertGreater(slide[1], camera[1]+camera[3])
                self.assertAlmostEqual(slide[2]/slide[3], 16/9)
                self.assertLessEqual(slide[1]+slide[3], size[1])
                box = [.06, .09, .25, .2]
                authored, = self.trace("slide-pip", size, {**props, "box":box}, [70])
                for position, fraction, length in zip(authored["clips"][-1], box, size*2):
                    self.assertAlmostEqual(position, fraction*length)

    def test_real_logo_keeps_its_aspect_ratio_inside_a_disc_or_slate(self):
        for name in ("disc-endcard", "brand-slate"):
            for size in SIZES:
                with self.subTest(artifact=name, size=size):
                    results = self.page.evaluate("""([id,width,height])=>{
                      const canvas=document.createElement("canvas"), mark=document.createElement("canvas");
                      canvas.width=width; canvas.height=height;
                      const g=canvas.getContext("2d"), result=[];
                      let clip;
                      const rect=g.rect.bind(g);
                      g.rect=(...args)=>{clip=args;rect(...args);};
                      g.drawImage=(item,x,y,w,h)=>{
                        const t=g.getTransform();
                        result.push({box:[t.e+x,t.f+y,w,h],clip});
                      };
                      for (const [w,h] of [[720,160],[160,720]]){
                        mark.width=w;mark.height=h;
                        LineWorldMotion.artifact(g,id,8,{mark:{lineWorldMedia:true,element:mark,fit:"cover"}});
                      }
                      return result;
                    }""", [name, *size])
                    self.assertEqual(len(results), 2)
                    for row, ratio in zip(results, [720/160,160/720]):
                        self.assertAlmostEqual(row["box"][2]/row["box"][3], ratio)
                        for edge, bound in zip(row["box"], row["clip"]):
                            self.assertAlmostEqual(edge, bound, delta=.0001)

    def test_square_demo_slide_keeps_the_schedule_below_the_camera(self):
        for width in (320, 512):
            with self.subTest(square=width):
                rows = self.page.evaluate("""size=>{
                  const canvas=document.createElement("canvas");
                  canvas.width=canvas.height=size;
                  const ctx=canvas.getContext("2d"), words=[];
                  const draw=ctx.fillText.bind(ctx);
                  ctx.fillText=function(text,x,y,...rest){
                    const m=this.measureText(text), t=this.getTransform();
                    const top=t.transformPoint({x,y:y-m.actualBoundingBoxAscent}).y;
                    const bottom=t.transformPoint({x,y:y+m.actualBoundingBoxDescent}).y;
                    words.push([String(text),top,bottom]);
                    draw(text,x,y,...rest);
                  };
                  LineWorldPresets.drawArtifact(ctx,"slide-pip",4);
                  return words;
                }""", width)
                self.assertEqual({t for t,_,_ in rows},
                                 {"Salidas por hora", "6","9","12","8","06 h","10 h","14 h","18 h"})
                for text, top, bottom in rows:
                    self.assertGreater(top, .275*width, text)
                    self.assertGreaterEqual((bottom-top)*min(1,390/width), 10, text)

    def test_orbit_and_disc_keep_text_clear_of_the_edges(self):
        for size in SIZES:
            for x,y in [(0,0),(.74,.39),(1,1)]:
                with self.subTest(size=size, center=(x,y)):
                    frame, = self.trace("orbital-caption", size, dict(x=x, y=y, title="Andén\n2"), [140])
                    cx, cy, radius = frame["circles"][-1]
                    self.assertGreater(radius, 0)
                    self.assertGreater(min(cx, cy, size[0]-cx, size[1]-cy), radius)
                    self.assert_labels(frame["labels"], size)
            for final_y in (.12, .34, .50, .82):
                with self.subTest(size=size, final_y=final_y):
                    props = dict(COPY["disc-endcard"], finalY=final_y)
                    frame, = self.trace("disc-endcard", size, props, [192])
                    _, cy, radius = frame["circles"][0]
                    self.assertGreater(min(cy, size[1]-cy), radius)
                    for line in frame["labels"][1:]:
                        self.assertTrue(line["bottom"] < cy-radius or line["y"] > cy+radius)

    def test_labels_respect_focal_point_caption_position_and_speaker_side(self):
        for size in SIZES:
            with self.subTest(size=size):
                media = dict(lineWorldMedia=True, focal=[.5, .82])
                caption = dict(media=media, title="Andén central")
                top, = self.trace("caption-overlay", size, caption, [48])
                bottom, = self.trace("caption-overlay", size, {**caption, "position":"bottom"}, [48])
                self.assertLess(top["labels"][-1]["bottom"], .30*size[1])
                self.assertGreater(bottom["labels"][0]["y"], .70*size[1])
                left, right = [self.trace("speaker-id", size, dict(title="Ana",side=side), [48])[0]
                               for side in ("left","right")]
                self.assertLess(left["labels"][0]["inkRight"], right["labels"][0]["x"])

    def test_list_respects_supplied_cues_and_red_emphasis(self):
        result = self.page.evaluate("""()=>{
          const canvas=document.createElement("canvas");
          canvas.width=320;canvas.height=568;
          const g=canvas.getContext("2d"), result=[];
          const props={items:["Llegada",{text:"Cambio de andén",accent:true},"Salida"],starts:[0,2,5]};
          for(const t of [1.9,3,4.96,6,3]){
            const labels=[];
            g.fillText=function(text,x,y){labels.push({text,x,y,ink:this.fillStyle});};
            LineWorldMotion.artifact(g,"keypoint-list",t,props);
            result.push(labels);
          }
          return result;
        }""")
        first, second, hold, last, sought = result
        self.assertEqual([w["text"] for w in first], ["Llegada"])
        self.assertEqual(second, hold)
        self.assertEqual(second, sought)
        self.assertEqual([w["text"] for w in last], ["Llegada", "Cambio de andén", "Salida"])
        self.assertEqual([w["text"] for w in last if w["ink"] == "#9e1b32"], ["Cambio de andén"])


if __name__ == "__main__":
    unittest.main()
