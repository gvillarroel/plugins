#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Exercise offline inspectors with local project assets and real Chromium."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from inspect_template_motion import inspect_project


SCRIPTS = Path(__file__).resolve().parent


class LocalInspectors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)

    def test_item_capture_uses_query_and_relative_assets_from_another_directory(self):
        for asset in ("theme.css", "theme.js"):
            shutil.copyfile(SCRIPTS.parent / "assets/runtime" / asset, self.project / asset)
        entry = self.project / "Gráfico #1.html"
        entry.write_text("""<link rel="stylesheet" href="theme.css">
            <svg id="stage" width="640" height="360">
              <rect data-lw-surface="item" x="20" y="20" width="80" height="60"/>
            </svg>
            <script src="theme.js"></script>
            <script>
              if (location.search !== '?capture=1') throw Error('Missing capture mode');
              window.ready = fetch('times.json').then(r => r.json()).then(times => {
                window.renderAt = t => {
                  if (!times.includes(t)) throw Error('Missing scene time');
                  LineWorldTheme.finish(document.querySelector('#stage'));
                };
              });
            </script>""", encoding="utf-8")
        (self.project / "times.json").write_text("[0, 1]", encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPTS / "inspect_items.py"),
                                 "--html", entry.name, "--times", "0,1", "--output", "report.json",
                                 "--screenshot", "still.png"], cwd=self.project, capture_output=True)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        report = json.loads((self.project / "report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(len(report["states"]), 2)
        self.assertTrue((self.project / "still.png").is_file())

    def test_missing_asset_fails_even_when_motion_passes(self):
        (self.project / "story.json").write_text('{"width":640,"height":360}', encoding="utf-8")
        (self.project / "timing.json").write_text('{"duration":1,"fps":4}', encoding="utf-8")
        (self.project / "index.html").write_text("""
            <svg id="stage"><g id="world"><circle id="dot" r="3"/></g></svg>
            <script type="module" src="motion.mjs"></script>""", encoding="utf-8")
        (self.project / "motion.mjs").write_text("""
            window.ready = fetch("missing.json");
            window.renderAt = t => {
              document.querySelector('#world').setAttribute('transform', 'translate('+t+',0)');
              document.querySelector('#dot').setAttribute('cx', 20 + t);
              return {beat: 'travel'};
            };""", encoding="utf-8")
        result = inspect_project(self.project)
        self.assertEqual(result["peakSimultaneous"], 2)
        self.assertFalse(result["ok"])
        self.assertTrue(any("missing.json" in issue for issue in result["browserErrors"]))


if __name__ == "__main__":
    unittest.main()
