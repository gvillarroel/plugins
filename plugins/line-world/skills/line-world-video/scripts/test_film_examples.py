#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Keep the editable film examples, their measurements and their clocks reproducible."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import brief_film as studio
from one_bit_sea import Ocean
from request_route import route

EXAMPLES = studio.SKILL / "assets/examples/films"


class ExampleFilms(unittest.TestCase):
    def test_deliverable_clocks_without_writing(self):
        examples = {
            "mar": (1920,1080,30,360,1), "tinta": (1920,1080,30,540,4),
            "cinta-vertical": (1080,1920,30,480,3), "monitor-cuadrado": (1080,1080,25,350,2),
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "movies"
            for name, expected in examples.items():
                with self.subTest(example=name):
                    plan = studio.film(EXAMPLES / (name + ".json"), root, plan_only=True)
                    self.assertEqual((*[plan[k] for k in ("width","height","fps","frames")],
                                      len(plan["shots"])), expected)
                    self.assertFalse(plan["audio"])
            self.assertFalse(root.exists())

    def test_reported_coverage_is_measured_on_the_actual_grid(self):
        spec = studio.read(EXAMPLES / "tinta.json")
        *shots, chart = spec.pop("shots")
        self.assertEqual(len(shots), len(chart["rows"]))
        for shot, row in zip(shots, chart["rows"]):
            meta = studio.prepare_ocean({**spec, **shot})["notes"]["ocean"]
            self.assertEqual(meta["ink"], "#9e1b32")
            sea = Ocean(meta["width"] // meta["cell"], meta["height"] // meta["cell"],
                        **{k:meta[k] for k in ("horizon","seed","birds","sun","lighthouse","density")})
            n = meta["frames"]
            ink = sum(int(sea.frame(i / n).sum()) for i in range(n))
            self.assertEqual(row, dict(category=shot["title"], value=round(100*ink/(n*sea.w*sea.h), 2)))

    def test_route_and_standalone_renderer_agree_with_the_film(self):
        for size in ("360x640", "640x360", "320x320"):
            spec = route("Mar animado en one pixel style de " + size + " con pocos puntos")
            argv = spec["steps"][0]["argv"]
            w,h = map(int, size.split("x"))
            planned = studio.prepare_ocean(dict(width=w,height=h,ocean={}))["notes"]["ocean"]
            self.assertEqual(argv[argv.index("--cell")+1],str(planned["cell"]))
            self.assertNotIn("--birds",argv)
            with tempfile.TemporaryDirectory() as temp:
                movie = Path(temp) / "sea.mp4"
                command = [sys.executable, str(studio.SKILL/"scripts/one_bit_sea.py"),
                           "--size",size,"--fps","24","--seconds","0.5","--output",str(movie)]
                output = json.loads(subprocess.check_output(command))
                for key in ("density","horizon","sun","birds","lighthouse","seed","ink"):
                    self.assertEqual(output[key],planned[key])
        argv = route("Mar animado con gaviotas y sol a la izquierda")["steps"][0]["argv"]
        self.assertIn("--birds",argv)
        self.assertEqual(argv[argv.index("--sun")+1],"left")


if __name__ == "__main__":
    unittest.main()
