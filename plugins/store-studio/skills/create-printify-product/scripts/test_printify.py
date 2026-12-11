"""Exercise local print assets, previews and draft preparation without API calls."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import build_printify_payload as payload
import build_reference_preview as preview
import create_printify_product as create
import render_printify_asset as render
import upload_printify_image as upload
import validate_printify_asset as validate


class PrintifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = self.root / "spec.json"
        self.art = self.root / "art.png"
        self.output = self.root / "output.json"
        placements = {
            name: {"print_area": {"width": 4, "height": 4}, "default_transparent": name == "shirt"}
            for name in ("shirt", "wrap")
        }
        self.spec.write_text(json.dumps({"products": {"test": {"placements": placements}}}), encoding="utf-8")
        self.payload_args = [
            "--product-key", "mugs.mug_11oz", "--placement", "front", "--title", "Test",
            "--description", "Example", "--image-id", "local", "--output", str(self.output),
        ]

    def validate(self, placement="shirt", *extra):
        stream = io.StringIO()
        with redirect_stdout(stream):
            status = validate.main([
                "--spec", str(self.spec), "--product-key", "test", "--placement", placement,
                "--image", str(self.art), "--json", *extra,
            ])
        report = json.loads(stream.getvalue())
        self.assertEqual(status, 0 if report["ok"] or "--no-fail" in extra else 1)
        return report

    def test_palette_and_truecolor_png_use_transparency_metadata(self):
        for mode, transparent, visible in (("P", 0, 1), ("RGB", (0, 0, 0), (255, 0, 0))):
            with self.subTest(mode=mode):
                image = Image.new(mode, (4, 4), transparent)
                if mode == "P":
                    image.putpalette([0, 0, 0, 255, 0, 0])
                image.putpixel((1, 2), visible)
                image.save(self.art, transparency=transparent)
                report = self.validate()
                self.assertTrue(report["ok"], report)
                self.assertEqual(report["alpha"]["bbox"], [1, 2, 2, 3])
                self.assertTrue(self.validate("wrap")["warnings"])

    def test_blank_is_an_error_for_every_placement(self):
        Image.new("RGBA", (4, 4)).save(self.art)
        for placement in ("shirt", "wrap"):
            self.assertIn("no visible", self.validate(placement)["issues"][0])
        Image.new("RGB", (4, 4), "white").save(self.art)
        self.assertTrue(self.validate("wrap")["ok"])
        self.assertEqual(self.validate()["issues"], ["transparent placement expects an alpha channel"])

    def test_corrupt_opaque_image_stays_machine_readable(self):
        Image.new("RGB", (8, 8), "red").save(self.art)
        self.art.write_bytes(self.art.read_bytes()[:-24])
        self.assertIn("cannot decode", self.validate("wrap")["issues"][0])
        self.assertFalse(self.validate("wrap", "--no-fail")["ok"])

    def test_long_badge_text_fits_the_print_box(self):
        canvas = Image.new("RGBA", (1024, 300))
        render.centered_text(ImageDraw.Draw(canvas), (64, 20, 960, 280),
                             "I don't need AI creating Slop Code", render.font(150, bold=True), "white")
        left, _, right, _ = canvas.getbbox()
        self.assertGreaterEqual(left, 64)
        self.assertLessEqual(right, 960)
        self.assertGreater(right - left, 800)

    def test_preview_refuses_invalid_boxes_and_preserves_art(self):
        Image.new("RGBA", (10, 10), "red").save(self.art)
        base = self.root / "base.png"
        Image.new("RGB", (30, 30), "white").save(base)
        args = ["--reference-image", str(base), "--art", str(self.art)]
        for box in ("0,0,0,1", "0,0,1,nan", "0,0,0.01,1", "0.6,0,0.6,0.5"):
            with self.subTest(box=box), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                preview.main([*args, "--box", box, "--output", str(self.output)])
        self.assertFalse(self.output.exists())
        for path in (base, self.art):
            original = path.read_bytes()
            with self.assertRaisesRegex(SystemExit, "overwriting"):
                preview.main([*args, "--box", "0,0,1,1", "--output", str(path)])
            self.assertEqual(path.read_bytes(), original)

    def test_cover_fills_every_pixel(self):
        image = Image.new("RGBA", (100, 200), "blue")
        cropped = preview.fit_image(image, (29, 17), "cover")
        self.assertEqual(cropped.size, (29, 17))
        self.assertEqual(cropped.getchannel("A").getextrema(), (255, 255))

    def test_invalid_payload_options_never_write_a_draft(self):
        for option, value in (("--variant-ids", "1,1"), ("--variant-ids", "1,,2"),
                              ("--variant-ids", ""), ("--variant-ids", "-4"),
                              ("--x", "nan"), ("--angle", "inf"), ("--scale", "0"), ("--price", "-1")):
            with self.subTest(value=value), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                payload.main([*self.payload_args, option, value])
            self.assertFalse(self.output.exists())

    def test_variant_mapping_survives_dry_run(self):
        with redirect_stdout(io.StringIO()), patch.object(create, "post_product") as post:
            payload.main([*self.payload_args, "--variant-ids", "35, 12"])
            create.main(["--payload", str(self.output)])
            post.assert_not_called()
        draft = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual([v["id"] for v in draft["variants"]], [35, 12])
        self.assertEqual(draft["print_areas"][0]["variant_ids"], [35, 12])

    def test_output_collisions_stop_before_creating_anything(self):
        with patch.object(upload, "post_json") as post, self.assertRaisesRegex(SystemExit, "overwriting"):
            upload.main(["--file", str(self.art), "--output", str(self.art)])
        post.assert_not_called()
        with patch.object(create, "post_product") as post, self.assertRaisesRegex(SystemExit, "overwriting"):
            create.main(["--payload", str(self.output), "--output", str(self.output), "--post"])
        post.assert_not_called()
        with self.assertRaisesRegex(SystemExit, "overwriting"):
            render.main(["--product-key", "tops.bella_canvas_3001", "--placement", "front",
                         "--output", str(self.art), "--preview", str(self.art)])
        self.assertFalse(self.art.exists())


if __name__ == "__main__":
    unittest.main()
