#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Render a periodic one-ink ocean from an absolute clock. No external footage."""
from __future__ import annotations

import argparse
import json
import subprocess
from math import cos, sin, tau
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from ink_movie import choose_ink, export_movie
from ocean_grid import cell_size, horizon_for

DENSITIES = {"sparse": (24, .53), "medium": (32, .38), "rich": (40, .19)}


class Ocean:
    """All phase offsets are seeded once. Time never reseeds or advances random state."""

    def __init__(self, width=640, height=360, *, seed=7, horizon=None, density="sparse",
                 sun="right", lighthouse=False, birds=False):
        if horizon is None:
            horizon = horizon_for(width, height)
        if not (96 <= width <= 2048 and 72 <= height <= 2048):
            raise ValueError("Choose a grid of 96 to 2048 columns and 72 to 2048 rows.")
        if not .36 <= horizon <= .76 or density not in DENSITIES:
            raise ValueError("The horizon must be between .36 and .76. Choose sparse, medium or rich.")
        if sun not in ("left", "right", "none"):
            raise ValueError("Choose left, right or none for the sun.")
        self.w, self.h = width, height
        self.level = round(height * horizon)
        self.depth = height - self.level
        self.unit = min(height, width * .82)
        self.sx = round(width * .71)
        self.sy = self.level - round(self.unit * .163)
        self.sun, self.birds = sun, birds
        self.sky = Image.new("1", (width, height))
        rng = np.random.default_rng(seed)
        self.offsets = rng.uniform(0, tau, 16)
        self._coast(rng, lighthouse)
        count, self.threshold = DENSITIES[density]
        self.rows = max(8, round(count * (self.depth / 162)**.64))
        self.x = np.arange(width)[None, :]
        self.bands = np.arange(-4, self.rows + 4, dtype=float)[:, None]

    def _coast(self, rng, lighthouse):
        w, y, u = self.w, self.level, self.unit
        draw = ImageDraw.Draw(self.sky)
        if self.sun != "none":
            r = round(.083 * u)
            cx, cy = self.sx, self.sy
            # Cut fine gaps through the lower disc, like lines left by a woodcut.
            draw.ellipse((cx-r, cy-r, cx+r, cy+r), 1)
            for j in range(-r, r + 1):
                for i in range(-r, r + 1):
                    # A fixed screen on the sun. No per-frame stipple noise.
                    level = (j/r + .18) * 6.3
                    if ((i + j % 2) % 2)*4 + (i % 4)//2 + 2*(j % 2) < level:
                        draw.point((cx+i, cy+j), 0)
            for left, top, right in [(-2.2, .19, -.46), (-1.7, .35, -1.06),
                                     (.68, -.34, 2.22), (1.5, -.49, 2.65)]:
                yy = cy + round(top*r)
                draw.line((cx + round(left*r), yy, cx + round(right*r), yy), 1)

        # Quiet distant capes frame the moving area without filling the sky.
        for at_right, length, elevation in [(False, .162, .021), (True, .21, .053)]:
            n = max(2, round(w*length))
            t = np.linspace(0, 1, n)
            knots = [1, .88, .91, .76, .49, .54, .22, .18, .08, 0]
            ridge = np.interp(9*t, np.arange(10), knots)
            ridge += .052*np.sin(t*35) + rng.uniform(-.04, .04, n)
            for i, depth in enumerate(np.maximum(0, np.rint(ridge * elevation*u)).astype(int)):
                x = w-i-1 if at_right else i
                draw.line((x, y-int(depth), x, y), 1)
        if lighthouse:
            x = w - round(w*.073)
            unit = u / 360
            def silhouette(points, ink=1):
                draw.polygon([(round(x + a*unit), round(y - b*unit)) for a, b in points], ink)
            silhouette([(-8, 8), (-5, 41), (5, 41), (8, 8)])
            silhouette([(-1, 40), (-4, 15), (1, 16), (1, 40)], 0)
            silhouette([(-7, 42), (7, 42), (5, 39), (-5, 39)])
            silhouette([(-4, 43), (-4, 50), (4, 50), (4, 43)])
            silhouette([(-2, 44), (2, 44), (2, 48), (-2, 48)], 0)
            silhouette([(-6, 50), (0, 55), (6, 50)])

    def _flight(self, image, angle):
        draw = ImageDraw.Draw(image)
        # A small group glides on a rising air current. Wing tips bend on the upstroke.
        for i, (dx, dy, span) in enumerate([(-.065, .044, .019), (0, 0, .026), (.063, .025, .015)]):
            a = angle + .32*i
            cx = self.w*.485 + self.unit*(dx + .067*sin(a) + .009*sin(2*a))
            cy = self.sy + self.unit*(dy - .058 + .017*cos(a) - .005*sin(2*a))
            flap = .65*sin((5+i)*angle + 2*i) - .23
            r = max(3, self.unit*span)
            for side in (-1, 1):
                lift = flap + side*.18*cos(a)
                wing = [(0, .17), (.24, -.14 + .17*lift), (.54, -.30 + .46*lift),
                        (1, -.09 + lift), (.52, -.13 + .5*lift), (.19, .10 + .25*lift), (0, .30)]
                draw.polygon([(round(cx + side*r*x), round(cy + r*y)) for x, y in wing], 1)

    def frame(self, phase):
        phase = phase % 1
        angle = phase*tau
        image = self.sky.copy()
        if self.birds:
            self._flight(image, angle)
        mask = np.array(image, dtype=bool)
        x, p = self.x, self.offsets
        # A continuous train of three incoming waves per cycle. Project crest
        # spacing, width and height from far to near using the same depth.
        s = (self.bands + 3*phase) / self.rows
        z = np.maximum(s, 0)
        depth = z**1.72
        unit = self.unit
        world = (x - self.w*.5) / unit
        q = world/(.35 + z*.85)
        swell = np.sin(9*q + 24*s - angle + p[0])
        cross = np.sin(21*q - 49*s + 2*angle + p[1])
        chop = np.sin(43*q + 98*s - 3*angle + p[2])
        wave = swell + .46*cross + .18*chop
        y = self.level + self.depth*depth + unit*(.0003 + .014*depth)*wave
        # Continuous phase determines both the crest and where its stroke breaks.
        strength = (.56*np.cos(21*q - 86*s + angle + p[3])
                    + .38*np.cos(41*q + 75*s - 2*angle + p[4])
                    + .17*np.sin(90*q - 132*s + 2*angle + p[5])
                    + .10*np.sin(148*q + 216*s - angle + p[6])
                    + .20*wave)
        if self.sun != "none":
            delta = (x - self.sx) / unit + (.011 + .022*z)*cross
            reflection = np.exp(-np.square(delta / (.069 + .138*depth)))
            strength -= .77*reflection
        strength -= self.threshold - .06*(1-depth) - .08*depth
        yy = np.rint(y).astype(int)
        valid = (s > 0) & (yy > self.level) & (yy < self.h)
        row, col = np.nonzero(valid & (strength > 0))
        mask[yy[row, col], col] = True
        # A heavier underside gives the nearer folds their engraved shape.
        row, col = np.nonzero(valid & (yy+1 < self.h) & (strength > .42 - .35*depth))
        mask[yy[row, col]+1, col] = True
        # Broken hatching follows only the undersides of the nearest swells.
        for k in (2, 3, 4):
            below = strength + 1.1*depth - 1.02 - (k-2)*.15
            keep = (below > .6) | ((below > 0) & ((x+k) % 2 == 0))
            row, col = np.nonzero(valid & (yy+k < self.h) & keep)
            mask[yy[row, col]+k, col] = True
        # Intermittent horizon and a narrow path of reflected light.
        horizon = np.sin(x*.057 + p[7]) + .65*np.sin(x*.146 + p[8]) > -.7
        if self.sun != "none":
            horizon &= np.abs(x-self.sx) > unit*.057
        mask[self.level] |= horizon[0]
        return np.fliplr(mask) if self.sun == "left" else mask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help=".mp4 on paper or .mov with alpha")
    parser.add_argument("--size", default="1920x1080")
    parser.add_argument("--cell", type=int, help="Whole pixels per dot. Automatic for the requested size.")
    parser.add_argument("--seconds", type=float, default=12)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--density", choices=DENSITIES, default="sparse")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--horizon", type=float, help="Defaults to .66 in portrait and .55 otherwise.")
    parser.add_argument("--sun", choices=["left", "right", "none"], default="right")
    parser.add_argument("--lighthouse", action="store_true")
    parser.add_argument("--birds", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--ink", type=str.lower, help="Defaults to colorset1 primary red where legible.")
    parser.add_argument("--paper", type=str.lower, default="#ffffff", help="Surface, or expected backing for MOV.")
    args = parser.parse_args()
    try:
        width, height = map(int, args.size.lower().split("x"))
        if args.cell is None:
            args.cell = cell_size(width, height)
        if args.horizon is None:
            args.horizon = horizon_for(width, height)
        if args.cell < 1 or width % args.cell or height % args.cell:
            raise ValueError("Cell size must divide both dimensions.")
        ink, palette = choose_ink(args.ink, args.paper)
        ocean = Ocean(width//args.cell, height//args.cell, seed=args.seed, horizon=args.horizon,
                      density=args.density, sun=args.sun, lighthouse=args.lighthouse, birds=args.birds)
        receipt = export_movie(args.output, ocean.frame, width=width, height=height, cell=args.cell,
                               fps=args.fps, seconds=args.seconds, ink=ink, paper=args.paper)
        print(json.dumps(dict(receipt, colorset=palette, seed=args.seed, density=args.density, sun=args.sun,
                              lighthouse=args.lighthouse, birds=args.birds, horizon=args.horizon,
                              backing=args.paper)))
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
