#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11", "playwright>=1.51,<2"]
# ///
"""Verify an illustrated opening, a full-colour slide and their exact cut in the final movie."""
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import brief_film as studio


def frame(movie, number):
    frame = subprocess.check_output(["ffmpeg","-v","error","-i",str(movie),"-vf",f"select=eq(n\\,{number})",
                                     "-frames:v","1","-f","image2pipe","-vcodec","png","-"])
    return Image.open(io.BytesIO(frame)).convert("RGB")


class StillSequence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.assets = self.root / "imágenes"
        self.assets.mkdir()
        self.slide = self.assets / "página 1.png"
        Image.new("RGB",(320,320),(9,87,211)).save(self.slide)
        self.manifest = self.root / "film.json"
        self.project = self.root / "dest"
        self.first = {"still":{"scene":"gioconda"},"totalDuration":1}
        self.second = {"still":{"source":self.slide.name},"totalDuration":1.5}
        studio.write_json(self.assets/"brief.json",self.second)
        self.request = dict(width=320,height=320,fps=12,shots=[self.first,"imágenes/brief.json"])
        studio.write_json(self.manifest,self.request)

    def test_separate_scopes_and_source_owned_cache(self):
        pre = studio.film(self.manifest,self.project,plan_only=True)
        self.assertEqual(pre["frames"],30)
        self.assertEqual(pre["shots"][0]["ink"],"#9e1b32")
        self.assertIn("AI-generated",pre["shots"][0]["credit"])
        self.assertEqual(pre["shots"][1]["style"],"original")
        self.assertNotIn("ink",pre["shots"][1])
        self.assertFalse(self.project.exists())
        preview = studio.film(self.manifest,self.project,preview=True)
        html = Path(preview["preview"]).read_text(encoding="utf-8")
        self.assertNotIn(self.slide.name,html)
        self.assertNotIn(str(self.root),html)
        with patch("film_still.render_still",side_effect=AssertionError("unexpected second encode")):
            result = studio.film(self.manifest,self.project)
        video = Path(result["movie"])
        before = frame(video,11)
        after = frame(video,12)
        r,g,b = np.asarray(before,dtype=np.int16).transpose(2,0,1)
        self.assertTrue(np.any((r-g>65) & (r-b>50)))
        r,g,b = np.asarray(after,dtype=np.int16).transpose(2,0,1)
        self.assertTrue(np.all((b-r>120) & (b-g>80)))
        self.assertEqual(studio.digest(video),result["output_sha256"])
        self.assertTrue(studio.film(self.manifest,self.project,plan_only=True)["reused_film"])
        Image.new("RGB",(320,320),(5,179,14)).save(self.slide)
        update = studio.film(self.manifest,self.project)
        self.assertEqual(update["renders"],1)
        self.assertEqual(update["shots"][0]["picture"],result["shots"][0]["picture"])
        self.assertNotEqual(update["movie"],result["movie"])
        self.assertEqual(studio.digest(video),result["output_sha256"])
        self.assertGreater(frame(update["movie"],12).getpixel((80,80))[1],150)

    def test_preflight_before_first_frame_and_no_hidden_title(self):
        self.slide.unlink()
        with self.assertRaisesRegex(ValueError,"Shot 2"):
            studio.film(self.manifest,self.project,preview=True)
        self.assertFalse(self.project.exists())
        request = self.root/"intro.json"
        studio.write_json(request,dict(self.first,width=320,height=320,fps=24,title="Navegación"))
        report = studio.from_brief(request,self.project)
        self.assertEqual(report["delivery"],"rendered")
        self.assertEqual(report["status"],"still")
        self.assertEqual(studio.read(Path(report["receipt"]))["frames"],24)


if __name__=="__main__":
    unittest.main()
