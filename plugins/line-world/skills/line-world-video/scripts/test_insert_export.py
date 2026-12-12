# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "pillow>=11,<13"]
# ///
"""Exercise lossless overlay encoding, alpha, timing and failed publication."""
import base64
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from PIL import Image
from playwright.sync_api import sync_playwright
from inspect_focus import browser_path
import insert_export


class CapturePlanTests(unittest.TestCase):
    def test_unmarked_motion_keeps_every_tick_including_a_fractional_tail(self):
        frames, times, filters, _ = insert_export._clock(None, 3.51, 30)
        self.assertEqual(frames, 106)
        self.assertEqual(times, [i/30 for i in range(106)])
        self.assertEqual(filters, "format=argb")

    def test_hold_boundaries_round_inward_on_the_exact_frame_clock(self):
        frames, times, _, checks = insert_export._clock([.29, .611], 1.1, 100)
        self.assertEqual(frames, 110)
        self.assertEqual(times, [i/100 for i in range(110) if not 29 < i <= 61])
        self.assertTrue({28, 29, 61, 62} <= set(checks))


class InsertExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = cls.enterClassContext(sync_playwright())
        cls.browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(temp)
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        self.page.set_content("""<canvas width="96" height="54" id="overlay"></canvas>
          <script>
          window.insertCanvas = document.querySelector("canvas");
          const ctx = insertCanvas.getContext("2d");
          window.insertPlayer = {
            hold: [.25, .75],
            draw(t) {
              ctx.clearRect(0,0,96,54);
              const p = Math.min(1, t*4, (1-t)*4);
              if (p<=0) return;
              ctx.fillStyle = "#9e1b32";
              ctx.fillRect(Math.round(36*p),13,16,26);
              ctx.fillStyle = "rgba(0,80,255,.5)";
              ctx.fillRect(5,20,2,2);
            }
          };
          </script>""")

    def render(self, name, fps=24, duration=1):
        return insert_export.export(self.page, self.folder / name, width=96, height=54, fps=fps, duration=duration)

    def test_bundled_templates_produce_visible_transparent_poses_in_both_formats(self):
        assets = Path(__file__).resolve().parents[1] / "assets"
        font = base64.b64encode((assets / "fonts/space-grotesk.ttf").read_bytes()).decode("ascii")
        self.page.add_style_tag(content="@font-face{font-family:'Space Grotesk';font-weight:300 700;"
                                f"src:url(data:font/ttf;base64,{font}) format('truetype');}}")
        self.page.evaluate("""async () => { await document.fonts.load('600 40px "Space Grotesk"'); }""")
        for script in ("insert-icons.js", "video-inserts.js"):
            self.page.add_script_tag(path=str(assets / "runtime" / script))
        for item in json.loads((assets / "inserts/catalog.json").read_text(encoding="utf-8")):
            spec = item["spec"]
            for width, height in [(640, 360), (360, 640)]:
                with self.subTest(kind=spec["kind"], width=width):
                    self.page.evaluate("""([w,h,s]) => {
                        insertCanvas.width=w; insertCanvas.height=h;
                        window.insertPlayer=LineWorldInserts.create(insertCanvas,s);
                    }""", [width, height, spec])
                    target = self.folder / f"{item['id']}-{width}.png"
                    proof = insert_export.export(self.page, target, width=width, height=height,
                                                 fps=24, duration=spec["duration"])["verification"]
                    self.assertEqual(proof["alpha_range"], [0, 255])
                    x, y, right, bottom = proof["ink_bounds"]
                    self.assertTrue(0 < x < right < width and 0 < y < bottom < height)

    def test_png_pose_exact_time_and_paths_are_exclusive(self):
        self.page.evaluate("""() => {
            insertPlayer.draw = t => {
                ctx.clearRect(0,0,96,54);
                ctx.fillStyle = "#696969";
                ctx.fillRect(t*20,4,10,20);
            };
        }""")
        report = self.render("pose.png", duration=2.5)
        target = self.folder / "pose.png"
        self.assertEqual(report["at_s"], 1.5)
        with Image.open(target) as frame:
            self.assertEqual(frame.mode, "RGBA")
            self.assertEqual(frame.getbbox(), (30, 4, 40, 24))
        with self.assertRaisesRegex(ValueError, "unused"):
            self.render("pose.png")
        self.assertEqual(report["output_sha256"], hashlib.sha256(target.read_bytes()).hexdigest())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_real_argb_movie_keeps_every_tick_and_partial_alpha(self):
        name = "Tasa #1 · foto.mov"
        report = self.render(name)
        self.assertEqual((report["frames"], report["captures"], report["held_frames"]), (24, 12, 12))
        self.assertTrue(report["verification"]["lossless_rgba"])
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.folder / name),
                                       "-pix_fmt", "rgba", "-f", "rawvideo", "-"])
        size = 96*54*4
        self.assertEqual(len(raw), size*24)
        for i in range(24):
            frame = Image.frombytes("RGBA", (96, 54), raw[size*i:size*(i+1)])
            if i == 0:
                self.assertIsNone(frame.getbbox())
                continue
            x = 6*min(i,6,24-i)
            self.assertEqual(frame.getpixel((x+9,14)), (158,27,50,255))
            self.assertEqual(frame.getpixel((x+16,14))[3], 0)
            self.assertIn(frame.getpixel((5,20))[3], (127,128))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_fractional_framerate_preserves_the_hold_and_is_json_serializable(self):
        for numerator in (24000, 30000, 60000):
            with self.subTest(numerator=numerator):
                report = self.render(f"{numerator}.mov", fps=Fraction(numerator, 1001))
                self.assertEqual(json.loads(json.dumps(report))["fps"], f"{numerator}/1001")
                self.assertEqual(report["frames"], numerator // 1000)
                self.assertAlmostEqual(report["duration_s"], 1.001)
                self.assertTrue(report["verification"]["continuous_pts"])
                self.assertTrue(report["verification"]["lossless_rgba"])
                self.assertGreater(report["held_frames"], 0)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_full_tail_hold_and_nonintegral_clock(self):
        self.page.evaluate("""() => {
            const draw = insertPlayer.draw;
            insertPlayer.draw = () => draw(.5);
            insertPlayer.hold = [0,1.23];
        }""")
        report = self.render("static.mov", fps=7, duration=1.23)
        self.assertEqual((report["frames"], report["captures"]), (9,1))
        self.assertEqual(report["duration_s"], 9/7)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
    def test_wrong_hold_aborts_publication(self):
        self.page.evaluate("insertPlayer.hold=[0,1]")
        with self.assertRaisesRegex(ValueError, "RGBA pixels"):
            self.render("stale.mov")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_invalid_hold_or_blank_or_opaque_canvas(self):
        self.page.evaluate("insertPlayer.hold=[.75,.25]")
        with self.assertRaisesRegex(ValueError, "ordered interval"):
            self.render("backwards.mov")
        for paint in ("clearRect", "fillRect"):
            self.page.evaluate(f"insertPlayer.draw = () => ctx.{paint}(0,0,96,54)")
            with self.assertRaisesRegex(ValueError, "visible ink"):
                self.render("invalid.png")
        self.assertEqual(list(self.folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
