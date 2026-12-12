#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Publish and verify a one-ink layer without modifying its destination deck."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image

from colorset_contract import tokens


def _validate(meta):
    if meta["schema"] != "one-bit-layer/v1" or meta["scope"] not in ("element", "intro", "deck", "scene"):
        raise ValueError("Invalid layer schema or scope.")
    for key in ("target", "title"):
        if not isinstance(meta[key], str) or not meta[key].strip() or not meta[key].isprintable():
            raise ValueError(f"Expected a printable {key}.")
    w, h, cell = meta["width"], meta["height"], meta["cell"]
    if any(type(v) is not int or not 1 <= v <= 4096 for v in (w, h, cell)):
        raise ValueError("Invalid layer dimensions or cell size.")
    rect = meta["safeRect"]
    if rect is not None:
        if not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
            raise ValueError("Expected an integer text rectangle.")
        x, y, rw, rh = rect
        if not (0 <= x < x + rw <= w and 0 <= y < y + rh <= h):
            raise ValueError("Text rectangle falls outside the layer.")
    if meta["colorset"] not in ("colorset1", "colorset2"):
        raise ValueError("Unknown colorset.")
    allowed = tokens(meta["colorset"])
    ink, paper, backing = meta["ink"], meta["paper"], meta["backing"]
    surface = backing if paper == "transparent" else paper
    if ink not in allowed or surface not in allowed or backing not in allowed or ink == surface:
        raise ValueError("Choose distinct ink and surface tokens in the selected colorset.")
    return bytes.fromhex(surface[1:] + ink[1:])


def _coverage(mask, meta):
    if (not isinstance(mask, np.ndarray) or mask.dtype != np.bool_
            or mask.shape != (meta["height"], meta["width"]) or not mask.any()):
        raise ValueError("Expected a nonempty boolean ink mask at delivery size.")
    if meta["safeRect"]:
        x, y, width, height = meta["safeRect"]
        if mask[y:y + height, x:x + width].any():
            raise ValueError("Ink overlaps the reserved text area.")
    cell = meta["cell"]
    if cell > 1:
        for axis in (0, 1):
            changes = np.diff(mask, axis=axis).any(axis=1 - axis)
            if ((np.flatnonzero(changes) + 1) % cell).any():
                raise ValueError("Ink breaks the pixel grid.")
    return float(mask.mean())


def _svg_lines(mask, meta):
    """One closed rectangle per horizontal ink run, grouped by logical row."""
    h, w = mask.shape
    cell = meta["cell"]
    yield (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
           f'viewBox="0 0 {w} {h}" shape-rendering="crispEdges" role="img">')
    yield f'<title>{escape(meta["title"])}</title>'
    if meta["paper"] != "transparent":
        yield f'<rect width="{w}" height="{h}" fill="{meta["paper"]}"/>'
    yield f'<g fill="{meta["ink"]}">'
    for y in range(0, h, cell):
        row = mask[y, ::cell]
        if not row.any():
            continue
        edges = np.flatnonzero(np.diff(row, prepend=False, append=False)) * cell
        runs = np.minimum(edges, w).tolist()
        height = min(cell, h - y)
        path = "".join(f"M{a} {y}H{b}v{height}H{a}Z" for a, b in zip(runs[::2], runs[1::2]))
        yield f'<path d="{path}"/>'
    yield "</g></svg>"


def _hashes(root):
    hashes = {}
    for name in ("layer.png", "layer.svg", "preview.png"):
        with (root / name).open("rb") as handle:
            hashes[name] = hashlib.file_digest(handle, "sha256").hexdigest()
    return hashes


def _read_png(path, meta, palette, transparent):
    with path.open("rb") as stream:
        # PNG IHDR bytes 24 and 25 hold the bit depth and indexed color type.
        if stream.read(26)[24:] != b"\x01\x03":
            raise ValueError(f"{path.name} must be a 1-bit indexed PNG.")
        stream.seek(0)
        with Image.open(stream, formats=["PNG"]) as image:
            if (image.size != (meta["width"], meta["height"]) or image.n_frames != 1
                    or image.mode != "P" or image.getpalette() != list(palette)
                    or image.info.get("transparency") != (0 if transparent else None)):
                raise ValueError(f"Invalid dimensions, colors or transparency in {path.name}.")
            return np.asarray(image, dtype=bool)


def verify_layer(output: Path) -> dict:
    """Check the decoded PNG and require the exact safe SVG encoding of its pixels."""
    root = Path(output)
    try:
        meta = json.loads((root / "layer.json").read_text(encoding="utf-8"))
        palette = _validate(meta)
        if meta["sha256"] != _hashes(root):
            raise ValueError("Layer file digest mismatch.")
        mask = _read_png(root / "layer.png", meta, palette, meta["paper"] == "transparent")
        if _coverage(mask, meta) != meta["coverage"]:
            raise ValueError("Incorrect ink coverage.")
        if not np.array_equal(mask, _read_png(root / "preview.png", meta, palette, False)):
            raise ValueError("Preview pixels differ from the ink mask.")
        # Comparing canonical markup also rejects scripts, URLs and extra elements.
        with (root / "layer.svg").open("rb") as svg:
            for line in _svg_lines(mask, meta):
                expected = (line + "\n").encode("utf-8")
                if svg.read(len(expected)) != expected:
                    raise ValueError("SVG does not match the PNG ink runs.")
            if svg.read(1):
                raise ValueError("Unexpected content after the SVG.")
        return meta
    except (OSError, KeyError, TypeError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError(f"Invalid layer package: {error}") from error


def export_layer(output: Path, mask: np.ndarray, metadata: dict) -> dict:
    """Publish all four files together after validation. Never overwrite a layer."""
    root = Path(output)
    if root.exists() or root.is_symlink():
        raise ValueError(f"Choose a new output directory: {root}")
    try:
        palette = _validate(metadata)
        meta = dict(metadata, coverage=_coverage(mask, metadata))
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as workspace:
            stage = Path(workspace) / "layer"
            stage.mkdir()
            png = Image.fromarray(mask.astype(np.uint8))
            png.putpalette(palette)
            png.save(stage / "preview.png", bits=1)
            if meta["paper"] == "transparent":
                png.info["transparency"] = 0
            png.save(stage / "layer.png", bits=1)
            with (stage / "layer.svg").open("w", encoding="utf-8", newline="\n") as svg:
                for line in _svg_lines(mask, meta):
                    svg.write(line + "\n")
            meta["sha256"] = _hashes(stage)
            (stage / "layer.json").write_text(json.dumps(meta, indent=2, allow_nan=False) + "\n",
                                             encoding="utf-8", newline="\n")
            checked = verify_layer(stage)
            stage.rename(root)
            return checked
    except (OSError, KeyError, TypeError) as error:
        raise ValueError(f"Cannot export layer: {error}") from error


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        report = verify_layer(args.output)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({"valid": True, "scope": report["scope"], "coverage": report["coverage"]}))
