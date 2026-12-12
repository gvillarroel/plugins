"""A stale gallery must be detectable without any media dependencies."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import kit_gallery as gallery


class GalleryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.assets = Path(temporary.name)
        for file in ("kit-gallery.json", "kit-gallery.jpg"):
            shutil.copyfile(gallery.ASSETS / file, self.assets / file)
        shutil.copytree(gallery.ASSETS / "kits", self.assets / "kits")

    def test_every_bundled_kit_has_a_final_frame_and_receipt(self):
        count = gallery.check(self.assets, self.assets)
        self.assertEqual(count, len(list((self.assets / "kits").glob("*.json"))))
        records = gallery.read(self.assets / "kit-gallery.json")["kits"]
        for record in records.values():
            self.assertRegex(record["movie_sha256"], "^[a-f0-9]{64}$")
            self.assertGreater(record["frame"], 0)
            self.assertGreater(record["fps"], 0)

    def test_content_changes_and_new_or_missing_kits_invalidate_gallery(self):
        sample, removed = gallery.kits(self.assets)[:2]
        data = gallery.read(sample)
        sample.write_text(json.dumps(data), encoding="utf-8")
        gallery.check(self.assets, self.assets)
        data["brief"] = "Updated question"
        sample.write_text(json.dumps(data), encoding="utf-8")
        removed.rename(removed.with_name("renamed.json"))
        with self.assertRaises(ValueError) as caught:
            gallery.check(self.assets, self.assets)
        for name in (sample.stem, removed.stem, "renamed"):
            self.assertIn(name, str(caught.exception))

    def test_damaged_image_is_detected(self):
        (self.assets / "kit-gallery.jpg").write_bytes(b"truncated")
        with self.assertRaisesRegex(ValueError, "image differs"):
            gallery.check(self.assets, self.assets)


if __name__ == "__main__":
    unittest.main()
