#!/usr/bin/env python3
"""Build an approximate product preview over a saved Printify reference image."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from printify_paths import check_output


SKILL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path.cwd().resolve()
DEFAULT_TEMPLATES = SKILL_DIR / "references" / "preview-templates.json"


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def resolve_repo_path(value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return REPO_ROOT / path


def parse_box(value: str) -> tuple[float, float, float, float]:
    try:
        x, y, width, height = map(float, value.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Expected box as x,y,width,height") from exc
    if not all(math.isfinite(part) for part in (x, y, width, height)) or not (
        x >= 0 and y >= 0 and width > 0 and height > 0 and x + width <= 1 and y + height <= 1
    ):
        raise argparse.ArgumentTypeError("Box must have positive area and stay inside 0..1")
    return x, y, width, height


def fit_image(art: Image.Image, box_size: tuple[int, int], fit: str) -> Image.Image:
    box_w, box_h = box_size
    if art.width == 0 or art.height == 0:
        raise ValueError("Art image has invalid dimensions")
    if fit == "cover":
        # Crop during resampling so extreme aspect ratios never need a huge intermediate.
        return ImageOps.fit(art, box_size, method=Image.Resampling.LANCZOS)
    scale = min(box_w / art.width, box_h / art.height)
    new_size = (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
    return art.resize(new_size, Image.Resampling.LANCZOS)


def apply_opacity(image: Image.Image, opacity: float) -> Image.Image:
    if opacity >= 0.999:
        return image
    result = image.copy()
    alpha = result.getchannel("A").point(lambda value: int(value * opacity))
    result.putalpha(alpha)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--templates", type=Path, default=DEFAULT_TEMPLATES)
    parser.add_argument("--template-key", help="Preview template key from preview-templates.json.")
    parser.add_argument("--reference-image", type=Path, help="Override reference/background image.")
    parser.add_argument("--art", type=Path, required=True, help="Print artwork PNG to overlay.")
    parser.add_argument("--box", type=parse_box, help="Normalized overlay box: x,y,width,height.")
    parser.add_argument("--fit", choices=["contain", "cover"], default="contain", help="Use cover to crop full-wrap art into the visible mockup area.")
    parser.add_argument("--opacity", type=float, default=0.94)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 0 <= args.opacity <= 1:
        parser.error("--opacity must be between 0 and 1.")

    template: dict[str, Any] = {}
    if args.template_key:
        templates = load_json(args.templates).get("templates", {})
        if args.template_key not in templates:
            raise SystemExit(f"Unknown template key {args.template_key!r}. Available: {', '.join(sorted(templates))}")
        template = templates[args.template_key]

    reference_path = args.reference_image or template.get("reference_image")
    if not reference_path:
        raise SystemExit("--reference-image is required when no template key is used.")
    reference_path = resolve_repo_path(reference_path)
    art_path = resolve_repo_path(args.art)
    check_output(args.output, art_path, reference_path, args.templates)
    box = args.box
    if box is None:
        try:
            box = parse_box(",".join(map(str, template.get("art_box", []))))
        except (TypeError, argparse.ArgumentTypeError) as exc:
            parser.error(f"Provide --box or a valid template art_box. {exc}")

    with Image.open(reference_path) as source:
        base = ImageOps.exif_transpose(source).convert("RGBA")
    x_frac, y_frac, w_frac, h_frac = box
    box_px = (
        int(base.width * x_frac),
        int(base.height * y_frac),
        int(base.width * w_frac),
        int(base.height * h_frac),
    )
    if min(box_px[2:]) < 1:
        parser.error("The selected box is smaller than one pixel at this reference size.")
    with Image.open(art_path) as source:
        art = source.convert("RGBA")
    fitted = apply_opacity(fit_image(art, (box_px[2], box_px[3]), args.fit), args.opacity)
    x = box_px[0] + (box_px[2] - fitted.width) // 2
    y = box_px[1] + (box_px[3] - fitted.height) // 2
    base.alpha_composite(fitted, (x, y))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    base.save(args.output, optimize=True)
    print(json.dumps({"output": str(args.output), "reference": str(reference_path), "art": str(art_path), "box": list(box)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
