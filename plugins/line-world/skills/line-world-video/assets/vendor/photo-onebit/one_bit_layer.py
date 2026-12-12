#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11", "playwright>=1.52"]
# ///
"""Render a one-ink layer without flattening the host deck or movie."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from colorset_contract import palette, tokens
from sea_scene import sea_scene
from stylize_svg import (BAYER_MATRICES, color_hex, contrast_ratio, inspect_source,
                         parse_hex_color, render_source)

PORTRAIT = Path(__file__).resolve().with_name("gioconda.png")


def hex_token(value):
    return color_hex(parse_hex_color(value)).lower()


def paints(requested, ink, paper, backing):
    if paper != "transparent" and backing and backing != paper:
        raise ValueError("--backing describes the surface behind transparent ink. For an opaque layer use --paper.")
    backing = (backing or "#ffffff") if paper == "transparent" else paper

    def ratio(color):
        return contrast_ratio(parse_hex_color(color), parse_hex_color(backing))

    if ink is None:
        red = palette("colorset1")["roles"]["primary"]
        ink = red if ratio(red) >= 3 else max(("#000000", "#ffffff"), key=ratio)
    needed = {ink, backing}
    choices = ("colorset1", "colorset2") if requested == "auto" else (requested,)
    chosen = next((name for name in choices if needed.issubset(tokens(name))), None)
    if not chosen:
        raise ValueError("Use exact ink and backing tokens from the same colorset.")
    if ratio(ink) < 3:
        raise ValueError("Ink needs at least 3:1 contrast against the backing. Change the ink or surface.")
    return dict(colorset=chosen, ink=ink, paper=paper, backing=backing, contrast=round(ratio(ink), 3))


def dimensions(size, info, scope, cell):
    if size:
        try:
            w, h = map(int, size.lower().split("x"))
        except ValueError:
            raise ValueError("Supply --size WIDTHxHEIGHT, e.g. 1920x1080.") from None
    elif info and scope == "element":
        factor = 1440 / max(info.width, info.height)
        if info.kind == "raster":
            factor = min(1, factor)
        w, h = round(factor * info.width), round(factor * info.height)
    else:
        w, h = 1920, 1080
    if min(w, h) < 16 or max(w, h) > 4096:
        raise ValueError("Each edge must be between 16 and 4096 px.")
    if cell is None:
        # Keep small facial details at a higher resolution than landscape backgrounds.
        samples = 960 if info and scope == "intro" else 640
        cell = max(1, min(min(w, h) // 16, round(max(w, h) / samples)))
    if not 1 <= cell <= 32 or min(w, h) < cell * 16:
        raise ValueError("Use cells of 1 to 32 px and at least 16 cells per axis.")
    grid = math.ceil(w / cell), math.ceil(h / cell)
    if math.prod(grid) > 2_100_000:
        raise ValueError("Grid too dense for a portable SVG. Increase --cell or reduce --size.")
    return w, h, cell, grid


def layout(width, height, side, reserve):
    """Return the clean rectangle and the remaining viewport in logical pixels."""
    if side == "none":
        return None, (0, 0, width, height)
    if not .10 <= reserve <= .70:
        raise ValueError("--reserve must be a fraction between 0.10 and 0.70.")
    dx, dy = round(width * reserve), round(height * reserve)
    return {
        "left": ((0, 0, dx, height), (dx, 0, width-dx, height)),
        "right": ((width-dx, 0, dx, height), (0, 0, width-dx, height)),
        "top": ((0, 0, width, dy), (0, dy, width, height-dy)),
        "bottom": ((0, height-dy, width, dy), (0, 0, width, height-dy)),
    }[side]


def prepare_source(path, info, grid, viewport, fit, mask, invert):
    """Resample once at the final aspect. Do not flatten alpha into a black matte."""
    w, h = grid
    x, y, box_w, box_h = viewport
    if fit == "cover":
        x, y, box_w, box_h = 0, 0, w, h
    # Rasterize SVG at higher resolution before the single final grid reduction.
    scale = min(4096 / max(info.width, info.height),
                2 * max(box_w / info.width, box_h / info.height))
    if info.kind == "raster":
        scale = min(scale, 1)
    sw, sh = max(1, round(info.width * scale)), max(1, round(info.height * scale))
    rgba = render_source(path, sw, sh, 20000, info).convert("RGBA")
    if fit == "cover":
        art = ImageOps.fit(rgba, grid, method=Image.Resampling.LANCZOS)
    else:
        if max(info.aspect_ratio / box_w, 1 / info.aspect_ratio / box_h) > 1:
            raise ValueError("Source too narrow for this grid. Use smaller cells or a larger output.")
        art = ImageOps.contain(rgba, (box_w, box_h), method=Image.Resampling.LANCZOS)
        x += (box_w - art.width) // 2
        y += (box_h - art.height) // 2
    alpha = np.asarray(art.getchannel("A"), dtype=np.float32) / 255
    if not alpha.any():
        raise ValueError("The source is fully transparent.")
    mono = art.convert("L")
    visible = np.asarray(mono)[alpha > .5]
    if mask == "auto":
        flat = visible.size and int(visible.max()) - int(visible.min()) < 6
        mask = "alpha" if flat and alpha.min() < .5 and not invert else "luma"
    if mask == "alpha":
        if invert:
            raise ValueError("Use --invert with a luminance mask.")
        if alpha.min() == 1:
            raise ValueError("An alpha silhouette needs transparent source pixels.")
        amount = alpha
    else:
        if invert:
            mono = ImageOps.invert(mono)
        if visible.size:
            lo, hi = np.percentile(visible, [1, 99])
            if hi - lo > 36:
                if invert:
                    lo, hi = 255-hi, 255-lo
                # Use a restrained stretch to retain subtle midtones in skin and fabric.
                mono = mono.point(lambda p: .35*p + .65*(p-float(lo))*255/float(hi-lo))
        mono = mono.filter(ImageFilter.UnsharpMask(radius=1.15, percent=92, threshold=5))
        amount = (1 - np.asarray(mono, dtype=np.float32) / 255) * alpha
    plate = np.zeros((h, w), dtype=np.float32)
    plate[y:y+art.height, x:x+art.width] = amount
    return plate, mask


def reserve_space(plate, side, safe, fade):
    if safe is None:
        return
    h, w = plate.shape
    horizontal = side in ("left", "right")
    axis = w if horizontal else h
    blank = safe[2] if horizontal else safe[3]
    ramp = np.arange(axis, dtype=np.float32) - blank
    if side in ("right", "bottom"):
        ramp = ramp[::-1]
    if fade:
        t = np.clip(ramp / max(1, .20 * axis), 0, 1)
        weight = t * t * (3 - 2*t)
    else:
        weight = (ramp >= 0)
    plate *= weight if horizontal else weight[:, None]


def screen(plate, method, density):
    """Return one ink bit per cell. Tone is represented by area, never opacity."""
    if not .25 <= density <= 2:
        raise ValueError("--density must be between 0.25 and 2.")
    amount = np.clip(plate * density, 0, 1)
    if method == "diffuse":
        gray = Image.fromarray(np.rint(amount * 255).astype(np.uint8))
        return np.asarray(gray.convert("1", dither=Image.Dither.FLOYDSTEINBERG))
    h, w = amount.shape
    matrix = np.asarray(BAYER_MATRICES[8], dtype=np.float32)
    y, x = np.ogrid[:h, :w]
    threshold = (matrix[y % 8, x % 8] + .5) / 64
    if method == "engrave":
        # A second diagonal screen opens white channels in dense shadows.
        diagonal = ((x + 2*y) % 5 + .5) / 5
        threshold = .68 * threshold + .32 * diagonal
    return amount > threshold


def build(args):
    from layer_export import export_layer

    bundled = args.scene == "gioconda"
    path = PORTRAIT if bundled else args.source
    info = inspect_source(path, args.frame) if path else None
    width, height, cell, grid = dimensions(args.size, info, args.scope, args.cell)
    side = args.text_side
    if side is None:
        side = ("left" if width >= height else "top") if args.scope in ("deck", "intro") else "none"
    if side == "none" and args.reserve is not None:
        raise ValueError("Set --text-side to reserve space.")
    safe, viewport = layout(*grid, side, args.reserve if args.reserve is not None else .38)
    paper = args.paper or ("transparent" if args.scope == "element" else "#ffffff")
    palette = paints(args.colorset, args.ink, paper, args.backing)
    target = args.target if args.target is not None else {
        "intro": "intro", "deck": "all-slides", "scene": "current-scene", "element": "selected-element"
    }[args.scope]
    if not target.strip() or (args.scope == "deck" and args.target is not None):
        raise ValueError("Use a nonempty target for a single element or scene. A deck covers all slides.")
    fit = "cover"
    if info:
        if args.seed is not None or args.horizon is not None:
            raise ValueError("--seed and --horizon apply only to the sea.")
        fit = args.fit or ("cover" if not bundled and args.scope in ("deck", "scene") else "contain")
        plate, mask = prepare_source(path, info, grid, viewport, fit, args.mask, args.invert)
        with path.open("rb") as source_file:
            digest = hashlib.file_digest(source_file, "sha256").hexdigest()
        source = dict(name=path.name, kind=info.kind, frame=info.frame_index, mask=mask, fit=fit,
                      invert=args.invert, sha256=digest)
        if bundled:
            source["credit"] = "AI-generated illustration after Leonardo da Vinci's Mona Lisa."
    else:
        if args.frame or args.fit or args.mask != "auto" or args.invert:
            raise ValueError("--frame, --fit, --mask and --invert require artwork, not the sea generator.")
        focus = {"left": "right", "right": "left"}.get(side, "center")
        seed = args.seed if args.seed is not None else 7
        horizon = args.horizon if args.horizon is not None else {"top": .72, "bottom": .37}.get(side, .57)
        source = dict(kind="procedural", name="sea", focus=focus, seed=seed, horizon=horizon)
        plate = 1 - np.asarray(sea_scene(*grid, seed, horizon, focus), dtype=np.float32) / 255
    reserve_space(plate, side, safe, fit == "cover")
    method = args.dither or ("engrave" if info else "bayer")
    bits = screen(plate, method, args.density)
    if safe:
        x, y, w, h = safe
        # Error diffusion may leak one cell beyond the reserved edge.
        bits = bits.copy()
        bits[y:y+h, x:x+w] = False
        safe = [x*cell, y*cell, min(w*cell, width-x*cell), min(h*cell, height-y*cell)]
    if not bits.any():
        raise ValueError("No ink left. Check the source, polarity and reserved area.")
    pixels = bits.repeat(cell, axis=0).repeat(cell, axis=1)[:height, :width]
    title = {"gioconda": "La Gioconda", "sea": "Sea"}.get(args.scene) or path.stem
    metadata = dict(schema="one-bit-layer/v1", title=args.title or title,
                    scope=args.scope, target=target, source=source, width=width, height=height, cell=cell,
                    safeRect=safe, textSide=side, dither=method, density=args.density, **palette)
    return export_layer(args.output, pixels, metadata)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--source", type=Path, help="Local artwork or isolated subject, SVG or raster.")
    inputs.add_argument("--scene", choices=["sea", "gioconda"], help="Use an offline seascape or portrait.")
    parser.add_argument("--output", type=Path, required=True, help="New layer directory.")
    parser.add_argument("--scope", choices=["element", "intro", "scene", "deck"], default="element")
    parser.add_argument("--target", help="Stable ID of the selected object, intro or scene.")
    parser.add_argument("--title", help="Accessible SVG title. Never printed on the image.")
    parser.add_argument("--size", help="Final WIDTHxHEIGHT. Defaults to source aspect for elements or 1920x1080.")
    parser.add_argument("--cell", type=int, help="Integer pixel pitch, e.g. 3 for 640x360 cells at 1080p.")
    parser.add_argument("--ink", type=hex_token, help="Defaults to colorset1 primary red where legible.")
    parser.add_argument("--paper", type=lambda s: s if s == "transparent" else hex_token(s))
    parser.add_argument("--backing", type=hex_token, help="Actual color behind a transparent layer.")
    parser.add_argument("--colorset", choices=["auto", "colorset1", "colorset2"], default="auto")
    parser.add_argument("--text-side", choices=["none", "left", "right", "top", "bottom"])
    parser.add_argument("--reserve", type=float, help="Fraction kept completely free of ink.")
    parser.add_argument("--dither", choices=["bayer", "engrave", "diffuse"])
    parser.add_argument("--density", type=float, default=1)
    parser.add_argument("--seed", type=int)
    parser.add_argument("--horizon", type=float, help="Fraction of scene height.")
    parser.add_argument("--frame", type=int, default=0)
    parser.add_argument("--mask", choices=["auto", "luma", "alpha"], default="auto")
    parser.add_argument("--invert", action="store_true", help="Use bright source areas as ink.")
    parser.add_argument("--fit", choices=["cover", "contain"])
    try:
        result = build(parser.parse_args(argv))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
