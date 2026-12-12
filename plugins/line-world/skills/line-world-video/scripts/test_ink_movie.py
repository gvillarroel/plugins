#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26"]
# ///
"""Check logical pixels, timing, alpha and publication in real FFmpeg exports."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import numpy as np

from ink_movie import export_movie


def decoded(path, frames, width, height):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(path),
                                   "-pix_fmt", "rgba", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape(frames, height, width, 4)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and FFprobe")
class InkMovieTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.args = dict(width=48, height=30, cell=3, fps=8, seconds=1)

    def test_mp4_grid_and_phase(self):
        phases = []
        grid = np.zeros((10, 16), dtype=bool)

        def draw(phase):
            phases.append(phase)
            grid.fill(False)
            grid[3:6, round(phase * 8)] = True
            return grid  # A renderer can reuse its scratch buffer.

        target = self.root / "movie.mp4"
        report = export_movie(target, draw, ink="#000000", **self.args)
        json.dumps(report, allow_nan=False)
        self.assertEqual(phases, [i/8 for i in range(8)])
        self.assertEqual(report["frames"], 8)
        self.assertEqual(report["changed_steps"], 7)
        self.assertEqual(report["closing_change"], 6/160)
        self.assertEqual(report["coverage_min"], 3/160)
        self.assertFalse(report["alpha"])
        frames = decoded(target, 8, 48, 30)
        for i, frame in enumerate(frames):
            expected = np.full((30, 48), 255, dtype=int)
            expected[9:18, 3*i:3*i+3] = 0
            self.assertLess(np.abs(frame[:, :, 0] - expected).max(), 12)
        with self.assertRaises(ValueError):
            export_movie(target, draw, **self.args)
        self.assertEqual(len(phases), 8)

    def test_default_mp4_ink_and_paper(self):
        target = self.root / "red.mp4"
        report = export_movie(target, lambda t: np.indices((10, 16))[1] < 4 + round(8*t),
                              width=96, height=60, cell=6, fps=8, seconds=1)
        self.assertEqual(report["ink"], "#9e1b32")
        frames = decoded(target, 8, 96, 60).astype(int)
        self.assertLessEqual(np.abs(frames[:, 21, 9, :3] - [158, 27, 50]).max(), 5)
        self.assertLessEqual(np.abs(frames[:, 21, 87, :3] - 255).max(), 5)

    def test_mov_grid_and_exact_alpha(self):
        target = self.root / "alpha.mov"
        report = export_movie(target, lambda t: np.indices((7, 11))[1] <= round(4*t),
                              width=33, height=21, cell=3, fps=8, seconds=.5)
        self.assertTrue(report["alpha"])
        self.assertEqual(report["duration"], .5)
        frames = decoded(target, 4, 33, 21)
        self.assertTrue((frames[..., :3] == [158, 27, 50]).all())
        for i, frame in enumerate(frames):
            self.assertTrue((frame[:, :3*(i+1), 3] == 255).all())
            self.assertTrue((frame[:, 3*(i+1):, 3] == 0).all())

    def test_no_partial_export(self):
        target = self.root / "test.mp4"
        for bad in (np.zeros((10, 16), bool), np.zeros((10, 15), bool), np.zeros((10, 16), np.uint8)):
            with self.assertRaises(ValueError):
                export_movie(target, lambda t: bad, **self.args)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_dimensions_clock_and_color(self):
        for field in ({"width": 45}, {"width": 46}, {"cell": 0}, {"seconds": .01},
                      {"fps": False}, {"seconds": float("nan")}, {"ink": "#ffffff"}, {"ink": "red"}):
            with self.subTest(field=field), self.assertRaises(ValueError):
                export_movie(self.root / "test.mp4", lambda t: self.fail("Unexpected draw"), **(self.args | field))


if __name__ == "__main__":
    unittest.main()
