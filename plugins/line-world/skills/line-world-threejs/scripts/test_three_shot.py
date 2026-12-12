# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "Pillow>=11,<13"]
# ///
"""Exercise real offline Three.js rendering and the Line World overlay handoff."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import three_shot as studio


def example(name):
    return json.loads((studio.ASSETS / f"examples/{name}.json").read_text("utf8"))


class InputTests(unittest.TestCase):
    def test_omitted_and_automatic_palette_match_and_pins_win(self):
        for scene, selected in (("processor","colorset1"),("conveyor","colorset2")):
            data = example(scene)
            data.pop("colorset",None)
            default = studio.palette_decision(data)
            self.assertEqual(default, studio.palette_decision(data | {"colorset":"auto"}))
            self.assertEqual(default["selected"], selected)
            pinned = studio.palette_decision(data | {"colorset":selected})
            self.assertEqual(default["colors"], pinned["colors"])
            for pin in ("colorset1","colorset2"):
                result = studio.palette_decision(data | {"colorset":pin})
                self.assertEqual((result["selected"],result["reason"]), (pin,"explicit"))

    def test_pinned_guides_use_opposite_ends_of_the_gray_scale(self):
        data = example("conveyor") | {"colorset":"colorset1"}
        result = studio.palette_decision(data)
        self.assertEqual(result["colors"], ["#9e1b32", "#1c1c1c", "#e7e7e7"])
        self.assertTrue(result["needsCues"])

    def test_bad_specs(self):
        for changes in ({"scene":"../file"}, {"duration":True}, {"duration":float("nan")},
                        {"labels":["x"]}, {"colorset":"custom"}, {"typo":1}, {"fps":True}, {"fps":27},
                        {"width":360}, {"height":720}, {"width":360,"height":420},
                        {"labels": {"chip":"CPU", "sink":"Fan", "entry":"Board"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                studio.validate(example("processor") | changes)

    def test_delivery_edits_preserve_untouched_fields_and_label_ids(self):
        labels = {"board":"Placa de control", "sink":"Disipador de calor", "chip":"Procesador central"}
        original = example("processor") | {"labels":labels}
        first = studio.configure(original, size=720, framing="portrait", fps=30, colorset="colorset1")
        self.assertNotIn("width", original)
        self.assertEqual(studio.ordered_labels(first), [labels[k] for k in ("sink","chip","board")])
        self.assertEqual(studio.configure(first), first)
        second = studio.configure(first, size=1080)
        self.assertEqual((second["width"], second["height"], second["fps"]), (1080,1920,30))
        square = studio.configure(second, framing="square")
        self.assertEqual(square, second | {"height":1080})
        wide = studio.configure(square, framing="landscape", labels=[], duration=3)
        self.assertEqual(wide, square | {"width":1920,"labels":[],"duration":3})

    def test_safe_script_embedding(self):
        data = example("conveyor") | {"labels":["</script>", "__CORE__", "x"]}
        source = studio.html(data, 640, 360)
        self.assertEqual(source.count("</script>"), 1)
        self.assertIn("Three.js Authors", source)
        self.assertIn("Open Sans Project Authors", source)

    def test_unused_path(self):
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            studio.publish(Path(root), example("processor"), 640, 360, 24, [])


class LiveShots(unittest.TestCase):
    def test_square_processor_leaders_replay_pixel_exactly_on_the_export_canvas(self):
        from insert_export import _images, _inspect

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        browser = self.enterContext(studio.browser())
        gpu = browser.new_browser_cdp_session().send("SystemInfo.getInfo")["gpu"]["featureStatus"]
        self.assertFalse(gpu["2d_canvas"].startswith("enabled"))
        path = root / "scene.html"
        data = dict(scene="processor", duration=6, labels=["Disipador", "Procesador", "Placa"], fps=25)
        path.write_text(studio.html(data, 1080, 1080), "utf8")
        page = browser.new_page(offline=True)
        report, _ = studio.inspect(page, path)
        self.assertTrue(report["revision"])
        # Frame 90 is a verification sample. Alternating with earlier/later
        # poses exposed drift on the diagonal leader on accelerated Chromium.
        frames = [0, 90, 106, 107, 128, 149, 90, 67, 90, 74, 90, 92, 90, 99, 90]
        hashes = {}
        for index, png in zip(frames * 2, _images(page, [n / 25 for n in frames * 2]), strict=True):
            digest = _inspect(png, (1080, 1080), require_plate=True)["rgba_sha256"]
            self.assertEqual(hashes.setdefault(index, digest), digest, f"RGBA drift at frame {index}")
        self.assertEqual(len({hashes[n] for n in (0, 67, 74, 90, 92, 99, 106)}), 7)
        self.assertEqual(len({hashes[n] for n in (106, 107, 128, 149)}), 1)

    def test_offline_colors_framing_and_clock(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        browser = self.enterContext(studio.browser())
        palette = json.loads((studio.VIDEO / "assets/palettes/video-colors.json").read_text("utf8"))["colorsets"]
        for scene in studio.SCENES:
            for name in studio.COLORS:
                for w, h in ((640,360), (360,640), (360,360)):
                    with self.subTest(scene=scene, name=name, size=(w,h)):
                        page = browser.new_page(offline=True)
                        requests = []
                        page.on("request", lambda req: requests.append(req.url))
                        path = root / "scene.html"
                        data = example(scene) | {"colorset":name}
                        path.write_text(studio.html(data,w,h), "utf8")
                        report, png = studio.inspect(page,path)
                        effective = ("colorset1" if scene=="processor" else "colorset2") if name=="auto" else name
                        self.assertEqual(report["spec"]["colorset"], effective)
                        self.assertEqual(report["paletteDecision"]["requested"], name)
                        self.assertEqual(report["clock"], {"fps":24,"frames":144,"duration_s":6})
                        self.assertTrue(set(report["materials"]) <= set(palette[effective]["allowed"]))
                        self.assertIn(palette[effective]["roles"]["primary"], report["materials"])
                        self.assertEqual("#007298" in report["materials"], effective=="colorset2")
                        self.assertTrue(set(report["paletteDecision"]["colors"]) <= set(report["materials"]))
                        self.assertTrue(png.startswith(b"\x89PNG"))
                        self.assertFalse(any(url.startswith(("http:", "https:")) for url in requests))
                        ports = report["samples"][-1]["ports"]
                        self.assertEqual(len({p["id"] for p in ports}), 3)
                        self.assertTrue(all("label" in p for p in ports))
                        page.close()

    def test_unbreakable_label_identifies_the_port_before_publication(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shot"
        data = example("processor") | {"labels":["Sink", "X"*42, "Board"]}
        with self.assertRaisesRegex(ValueError, "chip"):
            studio.publish(target, data, 360, 640, 24, [])
        self.assertFalse(target.exists())

    def test_preview_replays_individual_frames_at_the_selected_rate(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        browser = self.enterContext(studio.browser())
        page = browser.new_page(offline=True)
        path = root / "scene.html"
        data = example("conveyor") | {"duration":2.25, "fps":30}
        path.write_text(studio.html(data,360,360), "utf8")
        report, _ = studio.inspect(page,path)
        self.assertEqual(report["clock"], {"fps":30,"frames":68,"duration_s":68/30})
        self.assertTrue(page.evaluate("""() => {
            const pixels = () => insertCanvas.toDataURL();
            renderFrame(12);
            const before = pixels();
            renderFrame(67);
            const hold = pixels();
            renderAt(12/30);
            return before !== hold && before === pixels();
        }"""))
        page.close()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_localized_labels_and_clocks_survive_movie_export_and_reopen(self):
        cases = (
            ("processor", "portrait", 25, {"board":"Placa de control", "sink":"Disipador de calor",
                                             "chip":"Procesador central"}),
            ("conveyor", "square", 30, {"exit":"Salida de carga", "entry":"Entrada principal",
                                         "reader":"Lector de barras"}),
        )
        for scene, shape, fps, labels in cases:
            with self.subTest(scene=scene), tempfile.TemporaryDirectory() as tmp:
                data = studio.configure(example(scene), size=360, framing=shape, fps=fps, duration=2, labels=labels)
                target = Path(tmp) / "shot"
                studio.publish(target, data, data["width"], data["height"], fps, ["mov","mp4"])
                saved = json.loads((target/"scene.json").read_text("utf8"))
                self.assertEqual(studio.configure(saved), data)
                report = json.loads((target/"receipt.json").read_text("utf8"))
                self.assertEqual(report["layout"]["maxLines"], 2)
                self.assertGreaterEqual(report["layout"]["fontPx"], 14)
                self.assertEqual(report["mp4"]["decoded_frames"], 2*fps)
                self.assertEqual(report["mp4"]["fps"], fps)
                self.assertTrue(report["overlay"]["verification"]["lossless_rgba"])
                for port in report["samples"][-1]["ports"]:
                    self.assertEqual(" ".join(port["lines"]), labels[port["id"]])
                    self.assertLessEqual(len(port["lines"]), 2)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
    def test_decoded_movies_and_no_labels(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "shot"
        data = example("processor") | {"labels":[], "duration":2.25}
        studio.publish(target, data, 640, 360, 24, ["mov","mp4"])
        report = json.loads((target / "receipt.json").read_text("utf8"))
        self.assertEqual(report["mp4"]["decoded_frames"],54)
        self.assertTrue(report["overlay"]["verification"]["lossless_rgba"])
        self.assertNotIn("label", report["samples"][2]["ports"][0])
        self.assertEqual(set(report["sha256"]), {"scene."+e for e in ("mov","mp4","png","json","html")})


if __name__ == "__main__":
    unittest.main()
