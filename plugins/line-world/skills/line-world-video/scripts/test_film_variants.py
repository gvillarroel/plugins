"""Test multi-format production, including source identity and time alignment."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import brief_film as studio

EXAMPLES = studio.SKILL / "assets/examples/films"


class FilmVariants(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.path = Path(area.name)
        self.project = self.path / "guion"
        self.manifest = self.path / "montaje.json"
        self.shot = {"intent":"compare-categories","unit":"kg","colorset":"auto",
                     "rows":[{"category":"A","value":1},{"category":"B","value":2}],
                     "totalDuration":2}
        self.spec = dict(width=1280,height=720,fps=24,shots=[self.shot])
        studio.write_json(self.manifest,self.spec)

    def test_plan_validates_every_size_before_export(self):
        manifest = EXAMPLES / "monitor-cuadrado.json"
        formats = ["16:9","9:16","1:1"]
        plan = studio.variants(manifest,self.project,formats,plan_only=True)
        self.assertEqual(list(plan["formats"]),["1920x1080","1080x1920","1080x1080"])
        for movie in plan["formats"].values():
            self.assertEqual([s["end_frame"] for s in movie["shots"]],[150,350])
            self.assertEqual([s["palette"] for s in movie["shots"]],["colorset1","colorset2"])
        self.assertFalse(self.project.exists())
        with self.assertRaisesRegex(ValueError,"1080x1350"):
            studio.variants(manifest,self.project,[*formats,"4:5"])
        self.assertFalse(self.project.exists())

    def test_no_ambiguous_sizes_or_unintended_format_overrides(self):
        for sizes in ([],["16:9","1920X1080"],["320x999"],["../../"],["16:10"],["0x320"]):
            with self.subTest(sizes=sizes), self.assertRaises(ValueError):
                studio.variants(self.manifest,self.project,sizes)
        explicit = dict(self.shot,width=1280,height=720)
        studio.write_json(self.manifest,dict(self.spec,shots=[explicit]))
        with self.assertRaisesRegex(ValueError,"conflicts"):
            studio.variants(self.manifest,self.project,["1280x720","720x1280"])
        self.assertFalse(self.project.exists())

    def test_edit_mid_batch_stops_before_writing(self):
        original = studio.plan_film
        def change_source(*args):
            result = original(*args)
            self.shot["rows"][0]["value"] += 1
            studio.write_json(self.manifest,self.spec)
            return result
        with patch.object(studio,"plan_film",side_effect=change_source):
            with self.assertRaisesRegex(ValueError,"inputs or cut times changed"):
                studio.variants(self.manifest,self.project,["1:1","9:16"])
        self.assertFalse(self.project.exists())

    def test_cli_export_reflows_and_keeps_manifest_untouched(self):
        original = self.manifest.read_bytes()
        command = [sys.executable,str(studio.SKILL/"scripts/line_world.py"),"film",
                   str(self.manifest),"--project",str(self.project),"--formats","640x360","360×640","360x360"]
        preview = json.loads(subprocess.check_output([*command,"--preview"]))
        final = json.loads(subprocess.check_output(command))
        self.assertEqual((final["delivery"],final["frames"],final["fps"]),("rendered",48,24))
        self.assertEqual(set(final["formats"]),{"640x360","360x640","360x360"})
        for name,item in final["formats"].items():
            self.assertTrue(Path(preview["formats"][name]["preview"]).is_file())
            movie = Path(item["movie"])
            self.assertEqual(studio.digest(movie),item["output_sha256"])
            report = studio.read(Path(item["receipt"]))
            self.assertEqual(report["shots"][0]["palette"],"colorset1")
            self.assertEqual(report["movie"]["frames"],48)
            self.assertEqual(name, str(report["movie"]["width"])+"x"+str(report["movie"]["height"]))
            self.assertTrue(movie.is_relative_to(self.project / "formats" / name))
        result = json.loads(subprocess.check_output([*command,"--plan"]))
        self.assertTrue(all(f["reused_film"] and not f["renders"] for f in result["formats"].values()))
        self.assertEqual(original,self.manifest.read_bytes())


if __name__=="__main__":
    unittest.main()
