#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "fonttools>=4.55,<5", "playwright>=1.52,<2", "Pillow>=10,<13",
#   "python-pptx>=1.0.2,<2", "shapely>=2.1,<3",
# ]
# ///
"""Exercise the offline image and reference routes through real PPTX files."""

import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from pptx import Presentation

import collection_slides as collection


class OfflineCollectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "portrait.jpg"
        picture = Image.new("RGB", (80, 40), "white")
        picture.paste("red", (0, 0, 40, 40))
        metadata = picture.getexif()
        metadata[274] = 6  # Display the stored pixels rotated 90 degrees clockwise.
        picture.save(self.source, exif=metadata)
        self.args = Namespace(source=self.source, manifest=None, name="album", expected=1,
                              output_dir=self.root / "result", original_url=None, frame_seconds=None,
                              mode="auto", volume_size=1, previews=True)

    @patch.object(collection, "sync_playwright", side_effect=AssertionError("Unexpected browser"))
    def test_single_photo_preserves_display_orientation(self, _browser):
        result = collection.build_collection(self.args)
        item, = result["items"]
        self.assertEqual(item["representation"], "image")
        with Image.open(self.args.output_dir / item["preview"]) as preview:
            self.assertEqual(preview.size, (40, 80))
            self.assertGreater(preview.getpixel((20, 60))[1], preview.getpixel((20, 20))[1])
        deck = Presentation(self.args.output_dir / item["deck"])
        photo = deck.slides[0].shapes[1]
        self.assertEqual(photo.height, photo.width * 2)

    @patch.object(collection, "sync_playwright", side_effect=AssertionError("Unexpected browser"))
    def test_references_and_images_keep_manifest_order_across_volumes(self, _browser):
        self.args.source = None
        self.args.expected = 3
        self.args.volume_size = 2
        self.args.manifest = self.root / "items.json"
        self.args.manifest.write_text(json.dumps({"cases": [
            {"id": "notes", "title": "Notes", "link": "https://example.org/notes"},
            {"id": "photo", "source": self.source.name},
            {"id": "detail", "title": "Detail", "link": "https://example.org/detail"},
        ]}), encoding="utf-8")
        result = collection.build_collection(self.args)
        self.assertEqual([(i["id"], i["representation"], i["slide"]) for i in result["items"]],
                         [("notes", "reference", 1), ("photo", "image", 2), ("detail", "reference", 1)])
        self.assertEqual([len(Presentation(self.args.output_dir / v["file"]).slides)
                          for v in result["volumes"]], [2, 1])

    @patch.object(collection, "sync_playwright", side_effect=AssertionError("Unexpected browser"))
    def test_editable_mode_still_rejects_raster_inputs(self, _browser):
        self.args.mode = "editable"
        with self.assertRaisesRegex(ValueError, "needs a snapshot"):
            collection.build_collection(self.args)
        self.assertFalse(self.args.output_dir.exists())


if __name__ == "__main__":
    unittest.main()
