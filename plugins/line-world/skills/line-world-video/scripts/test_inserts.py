# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "Pillow>=11,<13"]
# ///
"""Offline editor, data integrity, drawing and package regressions."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from playwright.sync_api import Error
from PIL import Image
import compose_insert
import inserts


class Catalog(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_init_roundtrip_and_no_overwrite(self):
        dest = self.root / "my_chart.json"
        args = ["init", "tendencia", "--output", str(dest)]
        inserts.main(args)
        self.assertEqual(inserts.items(str(dest))[0]["spec"], inserts.items("tendencia")[0]["spec"])
        with self.assertRaises(ValueError):
            inserts.unused(dest)
        with self.assertRaises(ValueError):
            inserts.unused(inserts.ROOT / "generated.png")

    def test_input_directory(self):
        with self.assertRaises(ValueError):
            inserts.items(str(self.root))
        for key in ("a", "b"):
            inserts.main(["init", "nombre", "--output", str(self.root / (key + ".json"))])
        self.assertEqual(["a", "b"], [r["id"] for r in inserts.items(str(self.root))])
        bad = self.root / "c.json"
        bad.write_text('{"kind":"comparison","before":NaN}')
        with self.assertRaises(ValueError):
            inserts.items(str(self.root))

    def test_format_options_have_one_authority(self):
        self.assertEqual(inserts.render_settings(), (1920, 1080, 24))
        self.assertEqual(inserts.render_settings(720, 25, True), (720, 1280, 25))
        for flag in ({"size": 1080}, {"fps": 24}, {"portrait": True}):
            with self.subTest(**flag), self.assertRaisesRegex(ValueError, "--match-video"):
                inserts.render_settings(**flag, match_video=self.root / "missing.mp4")

    def test_invalid_duration_or_anchored_position_cannot_publish(self):
        for name, target, flags, message in [
                ("nombre", "short.mov", ["--duration", "0.08"], "three frames"),
                ("nombre", "invalid.mov", ["--duration", "nan"], "positive"),
                ("nombre", "still.png", ["--duration", "5"], "--until"),
                ("llamada", "point.mov", ["--position", "bottom-left"], "target"),
                ("llamada", "point.mov", ["--reel-safe"], "target"),
                ("llamada", "point.mov", ["--caption-safe"], "target")]:
            with self.subTest(target=target, flags=flags):
                error = StringIO()
                with redirect_stderr(error), self.assertRaises(SystemExit):
                    inserts.main(["render", name, "--output", str(self.root / target), *flags])
                self.assertIn(message, error.getvalue())
                self.assertFalse((self.root / target).exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_one_second_reel_adopts_upright_camera_clock_and_fades_the_whole_figure(self):
        ffmpeg = ["ffmpeg", "-nostdin", "-v", "error"]
        if b"-display_rotation" not in subprocess.check_output([*ffmpeg, "-h", "full"]):
            self.skipTest("The test encoder cannot write a display matrix.")
        raw, video, layer, result = (self.root / name for name in ("raw.mp4", "clip.mov", "brief.mov", "done.mp4"))
        titles = self.root / "talk.srt"
        titles.write_text("1\n00:00:00,080 --> 00:00:00,900\nPedido confirmado\n", encoding="utf-8")
        subprocess.check_call([*ffmpeg, "-f", "lavfi", "-i",
                               "color=blue:s=144x108:r=30000/1001:d=1,"
                               "drawbox=x=0:y=0:w=72:h=108:color=red:t=fill,setsar=4/3",
                               "-f", "lavfi", "-i", "sine=d=1:r=48000", "-i", str(titles), "-c:v", "libx264",
                               "-c:a", "aac", "-c:s", "mov_text", "-metadata:s:s:0", "language=spa", str(raw)])
        subprocess.check_call([*ffmpeg, "-display_rotation", "90", "-i", str(raw), "-map", "0",
                               "-c", "copy", str(video)])
        stdout = StringIO()
        with redirect_stdout(stdout):
            inserts.main(["render", "recorrido", "--match-video", str(video), "--duration", "1",
                          "--caption-safe", "--reel-safe", "--position", "bottom-right", "--output", str(layer)])
        info = json.loads(stdout.getvalue())
        self.assertEqual((info["width"], info["height"], info["fps"]), (108,192,"30000/1001"))
        self.assertEqual((info["frames"], info["motion"]), (30, "short_fade"))
        self.assertGreaterEqual(info["held_frames"], 19)
        pixels = subprocess.check_output([*ffmpeg, "-i", str(layer), "-vf", "alphaextract",
                                          "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        size = 108*192
        masks = [pixels[i*size:(i+1)*size] for i in range(30)]
        self.assertEqual((max(masks[0]), max(masks[-1])), (0,0))
        self.assertTrue(0 < max(masks[1]) < max(masks[2]) < max(masks[10]) == 255)
        self.assertEqual(masks[6], masks[24])
        self.assertEqual(max(masks[10][146*108:]), 0)
        self.assertFalse(any(mask[y*108+91:(y+1)*108].strip(b"\0") for mask in masks for y in range(192)))
        plan = compose_insert.compose(video, layer, 0, result)
        self.assertEqual(plan["source_picture"], dict(width=144, height=108, rotation_degrees=90,
                                                    sample_aspect_ratio="4:3"))
        self.assertEqual(plan["decoded_frames"], 30)
        self.assertTrue(plan["audio"][0]["packets_verified"])
        self.assertEqual(plan["subtitles"][0]["language"], "spa")
        self.assertEqual(plan["subtitles"][0]["codec"], "mov_text")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_render_and_compose_native_four_by_five_at_fractional_rate(self):
        source, insert, result = (self.root / name for name in ("clip.mp4", "name.mov", "out.mp4"))
        subprocess.check_call(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                               "color=blue:s=192x240:r=30000/1001:d=6", "-c:v", "libx264", str(source)])
        output = StringIO()
        with redirect_stdout(output):
            inserts.main(["render", "nombre", "--match-video", str(source), "--caption-safe", "--reel-safe",
                          "--position", "bottom-right", "--duration", "4.5",
                          "--output", str(insert)])
        info = json.loads(output.getvalue())
        self.assertEqual((info["width"], info["height"], info["fps"]), (192, 240, "30000/1001"))
        self.assertEqual(info["frames"], 135)
        x, y, width, height = info["plate_bounds"]
        self.assertAlmostEqual(y + height, .76)
        self.assertAlmostEqual(x + width, math.floor(.85*192)/192)
        self.assertEqual(inserts.items("nombre")[0]["spec"]["position"], "bottom-left")
        plan = compose_insert.compose(source, insert, "45f", result)
        self.assertEqual(plan["end_frame_exclusive"], plan["frames"])
        self.assertEqual(plan["decoded_frames"], 180)
        sample = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "3", "-i", str(result),
                                          "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
        # The blue band reserved for subtitles stays clear of the white plate.
        self.assertGreater(max(sample[:182*192*3:3]), 230)
        self.assertLess(max(sample[185*192*3::3]), 20)
        self.assertLess(max(sample[(y*192+x)*3] for y in range(240) for x in range(167,192)), 20)


class LiveInserts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = cls.enterClassContext(inserts.session())

    def test_seek_and_static_pose_across_aspect_ratios(self):
        for item in inserts.items():
            for w, h in ((640, 360), (360, 640), (480, 480)):
                with self.subTest(item=item["id"], w=w, h=h):
                    layout = inserts.prepare(self.page, item["spec"], w, h)
                    x, y, width, height = layout["plate_bounds"]
                    self.assertGreater(min(x, y, 1-x-width, 1-y-height), .05)
                    self.assertTrue(self.page.evaluate("""() => {
                        const p=insertPlayer;
                        function image(t){p.draw(t);return insertCanvas.toDataURL();}
                        const zero=image(0), moving=image(.3), still=image(p.hold[0]);
                        return zero!==moving && moving!==still && image(p.duration)===zero &&
                            image(p.hold[1])===still && image(p.duration-.12)!==still &&
                            image(-1)===zero && image(.3)===moving;
                    }"""))

    def test_validate_before_drawing(self):
        for key, changes in [
            ("cambio", {"after": -1}), ("proporcion", {"total": 0}), ("etapa", {"index": 5}),
            ("tendencia", {"points": [[0, 3], [0, 4]]}), ("tendencia", {"points": [[0, None], [1, None]]}),
            ("recorrido", {"nodes": []}), ("llamada", {"target": [.5, 1]}), ("nombre", {"kind": ["speaker"]}),
            ("nombre", {"name": "w" * 100}), ("cifra", {"duration": 1}), ("cifra", {"icon": "unknown"}),
            ("meta", {"goal": 0}), ("meta", {"current": -2}), ("lista", {"done": 4}),
            ("categorias", {"rows": [{"label":"A","value":1},{"label":"B","value":-1}]}),
            ("cita", {"quote": " "}), ("cita", {"captionSafe": "false"}),
            ("cita", {"reelSafe": 1}), ("llamada", {"reelSafe": True}),
            ("cifra", {"position": "center"}), ("fuente", {"typo": True})
        ]:
            with self.subTest(key=key, changes=changes), self.assertRaises(Error):
                inserts.prepare(self.page, inserts.items(key)[0]["spec"] | changes, 1280, 720)

    def test_percentage_rounding(self):
        for part, total, expected in [(0, 10, "0 %"), (10, 10, "100 %"), (1, 3, "≈33,3 %"),
                                      (1, 3000, "<0,1 %"), (2999, 3000, ">99,9 %")]:
            spec = inserts.items("proporcion")[0]["spec"] | dict(part=part, total=total)
            inserts.prepare(self.page, spec, 1280, 720)
            self.assertIn(expected, self.page.evaluate("""() => {
                const ctx=insertCanvas.getContext('2d'), seen=[];
                ctx.fillText=text=>seen.push(text);
                insertPlayer.draw(2);
                return seen;
            }"""))

    def test_null_breaks_trend_and_times_have_proportional_spacing(self):
        spec = inserts.items("tendencia")[0]["spec"] | {"points": [[0, 0], [1, 3], [2, None], [4, -1]]}
        inserts.prepare(self.page, spec, 1600, 900)
        lines = self.page.evaluate("""() => {
            const g=insertCanvas.getContext('2d'), paths=[];
            let a,b;
            g.moveTo=x=>a=x;g.lineTo=x=>b=x;
            g.stroke=()=>{if(g.lineWidth===5)paths.push([a,b])};
            insertPlayer.draw(3);
            return paths;
        }""")
        self.assertEqual(lines, [[128, 128 + (714-45-128)/4]])

    def test_offline_editor_and_literal_untrusted_text(self):
        rows = inserts.items()
        rows[0]["spec"]["team"] = "</script><b>"
        page = self.page.context.browser.new_page(offline=True)
        self.addCleanup(page.close)
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        page.set_content(inserts.gallery(rows))
        page.wait_for_selector('#stage[data-id="nombre"]', timeout=3000)
        self.assertEqual(page.locator("#templates button").count(), len(rows))
        page.click('#templates button[data-id="cambio"]')
        page.click("#portrait")
        self.assertEqual(page.locator("#stage").get_attribute("data-format"), "portrait")
        page.click("#edit")
        page.fill("#spec", "{}")
        page.click("#apply")
        self.assertTrue(page.locator("#edit-error").is_visible())
        spec = inserts.items("cambio")[0]["spec"] | {"after": 0}
        page.fill("#spec", inserts.dump(spec))
        page.click("#apply")
        with page.expect_download(timeout=4000) as file:
            page.click("#json")
        self.assertEqual(json.loads(file.value.path().read_text("utf-8")), spec)
        self.assertFalse([url for url in requests if url.startswith(("http:", "https:"))])

    def test_bar_scales_and_overachievement(self):
        def bars(key, changes):
            inserts.prepare(self.page, dict(inserts.items(key)[0]["spec"], **changes), 1600, 900)
            return self.page.evaluate("""() => {
                const ctx=insertCanvas.getContext('2d'), seen=[];
                ctx.fillRect=(x,y,w,h)=>seen.push([x,w,h]);
                insertPlayer.draw(2);
                return seen;
            }""")
        rows = [{"label": str(i), "value": v} for i, v in enumerate([0, 5, 10, 10])]
        self.assertEqual([w for x,w,h in bars("categorias", dict(rows=rows)) if h==24],
                         [292, 292, 146, 292, 292, 292, 292])
        self.assertIn([332, 4, 36], bars("meta", dict(current=180, goal=90)))

    def test_caption_safe(self):
        for row in inserts.items():
            if row["id"] == "llamada":
                continue
            spec = dict(row["spec"], captionSafe=True, position="bottom-right")
            for size in [(1280, 720), (720, 1280)]:
                _, y, _, height = inserts.prepare(self.page, spec, *size)["plate_bounds"]
                self.assertAlmostEqual(y+height, .76)

    def test_reel_margin_preserves_native_size_and_works_in_all_corners(self):
        for row in inserts.items():
            if row["id"] == "llamada":
                continue
            for w, h in ((360, 640), (362, 454), (320, 320), (640, 360)):
                plain = inserts.prepare(self.page, row["spec"], w, h)
                before = self.page.evaluate("() => insertCanvas.toDataURL()")
                disabled = inserts.prepare(self.page, dict(row["spec"], reelSafe=False), w, h)
                self.assertEqual(disabled, plain)
                self.assertEqual(self.page.evaluate("() => insertCanvas.toDataURL()"), before)
                limit = math.floor(w*.85)
                for corner in ("top-left", "top-right", "bottom-left", "bottom-right"):
                    with self.subTest(id=row["id"], size=(w,h), corner=corner):
                        spec = dict(row["spec"], position=corner, reelSafe=True, captionSafe=True)
                        x, y, width, height = inserts.prepare(self.page, spec, w, h)["plate_bounds"]
                        self.assertGreaterEqual(x, .055 - 1e-9)
                        self.assertLessEqual(x+width, limit/w + 1e-9)
                        self.assertLessEqual(y+height, .76 + 1e-9)
                        self.assertAlmostEqual(width, min(plain["plate_bounds"][2], (limit-math.ceil(w*.055))/w))
                        self.assertTrue(self.page.evaluate("""limit => {
                            const c=insertCanvas, ctx=c.getContext('2d');
                            for (const t of [.2, 2, insertPlayer.duration-.15]) {
                                insertPlayer.draw(t);
                                if (ctx.getImageData(limit,0,c.width-limit,c.height).data.some(v=>v)) return false;
                            }
                            return true;
                        }""", limit))

    def test_gallery_reel_guides_and_json_are_optional_and_excluded_from_png(self):
        page = self.page.context.browser.new_page(offline=True, viewport={"width": 390, "height": 844})
        self.addCleanup(page.close)
        page.set_default_timeout(4000)
        page.set_content(inserts.gallery(inserts.items()))
        page.click("#portrait")
        page.click('#templates button[data-id="recorrido"]')
        page.select_option("#position", "bottom-right")
        self.assertFalse(page.is_checked("#reel-safe"))
        page.check("#caption-safe")
        page.check("#reel-safe")
        self.assertTrue(page.locator("#stage[data-reel-safe]").is_visible())
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        with page.expect_download() as data:
            page.click("#json")
        spec = json.loads(data.value.path().read_text("utf-8"))
        self.assertTrue(spec["reelSafe"] and spec["captionSafe"])
        with page.expect_download() as image:
            page.click("#png")
        with Image.open(image.value.path()) as frame:
            self.assertEqual(frame.size, (1080, 1920))
            _, _, right, bottom = frame.getchannel("A").getbbox()
            self.assertEqual(right, 918)
            self.assertLessEqual(bottom, math.ceil(.76*1920))
        page.click('#templates button[data-id="llamada"]')
        self.assertFalse(page.is_visible("#reel-option"))
        self.assertFalse(page.locator("#stage[data-reel-safe]").count())
        page.click('#templates button[data-id="recorrido"]')
        self.assertTrue(page.is_checked("#reel-safe"))
        page.uncheck("#reel-safe")
        self.assertFalse(page.locator("#stage[data-reel-safe]").count())

    def test_local_plate_and_target_never_enter_the_background(self):
        page = self.page.context.browser.new_page(offline=True)
        self.addCleanup(page.close)
        page.set_default_timeout(4000)
        html = Path(self.enterContext(tempfile.TemporaryDirectory())) / "gallery.html"
        inserts.write(html, inserts.gallery(inserts.items()))
        page.goto(html.as_uri())
        page.check("#caption-safe")
        page.click("#edit")
        self.assertTrue(json.loads(page.input_value("#spec"))["captionSafe"])
        page.click("#cancel")
        page.select_option("#position", "top-right")
        page.click("#edit")
        self.assertEqual(json.loads(page.input_value("#spec"))["position"], "top-right")
        page.click("#cancel")
        page.click('#templates button[data-id="llamada"]')
        page.set_input_files("#media", inserts.ASSETS / "inserts/warehouse.jpg")
        stage = page.locator('#stage[data-bg="local"]')
        stage.wait_for()
        stage.click(position={"x": 5, "y": 5})
        page.click("#edit")
        self.assertEqual(json.loads(page.input_value("#spec"))["target"], [.03, .03])
        page.click("#cancel")
        with page.expect_download() as local:
            page.click("#png")
        pixels = local.value.path().read_bytes()
        page.click('#backgrounds button[data-bg="grid"]')
        with page.expect_download() as grid:
            page.click("#png")
        self.assertEqual(pixels, grid.value.path().read_bytes())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_native_square_pack_replays_its_frame_based_plan(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = root / "square.mp4"
        target = root / "layers"
        subprocess.check_call(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                               "color=blue:s=160x160:r=24000/1001:d=12", "-c:v", "libx264", str(source)])
        rows = inserts.items("nombre") + inserts.items("fuente")
        info = inserts.pack(self.page, rows, target, None, None, [False], match_video=source)
        self.assertEqual([r["fps"] for r in info["files"] if r["codec"] == "qtrle"], ["24000/1001"]*2)
        self.assertTrue(all(r["width"] == r["height"] == 160 for r in info["files"]))
        timeline = target / "plan-original.json"
        self.assertEqual(inserts.load(timeline), [{"insert": "original/nombre.mov", "at": "0f"},
                                                  {"insert": "original/fuente.mov", "at": "132f"}])
        result = compose_insert.compose(source, output=root / "square-out.mp4", timeline=timeline)
        self.assertEqual([r["start_frame"] for r in result["inserts"]], [0, 132])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_pack_publication_and_rollback(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        target = root / "pack"
        rows = inserts.items("nombre")
        result = inserts.pack(self.page, rows, target, 720, 24, [True])
        self.assertEqual(len(result["files"]), 2)
        self.assertTrue((target / "vertical/nombre.mov").is_file())
        self.assertTrue((target / "galeria.html").is_file())
        self.assertTrue((target / "catalogo.png").read_bytes().startswith(b"\x89PNG"))
        icons = list((target / "iconos").glob("*.svg"))
        self.assertEqual(len(icons), 18)
        for icon in icons:
            self.assertEqual(ElementTree.parse(icon).getroot().attrib["viewBox"], "0 0 24 24")
        self.assertEqual(inserts.load(target / "plan-vertical.json"),
                         [{"insert": "vertical/nombre.mov", "at": 0}])
        self.assertLess(result["files"][0]["captures"], 24)
        with self.assertRaises(ValueError):
            inserts.pack(self.page, rows, target, 720, 24, [True])
        rows[0]["spec"]["duration"] = 0
        with self.assertRaises(Error):
            inserts.pack(self.page, rows, root / "bad", 720, 24, [True])
        self.assertEqual(list(root.iterdir()), [target])


if __name__ == "__main__":
    unittest.main()
