#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11", "playwright>=1.52"]
# ///
"""Render a static one-ink layer from the standalone Line World bundle."""
import runpy
import sys
from pathlib import Path


if __name__ == "__main__":
    engine = Path(__file__).resolve().parents[1] / "assets/vendor/photo-onebit"
    sys.path.insert(0, str(engine))
    runpy.run_path(str(engine / "one_bit_layer.py"), run_name="__main__")
