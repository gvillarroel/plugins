"""Seeded grayscale seascape for one-bit layers. All drawing is local and original."""

import math

import numpy as np
from PIL import Image, ImageDraw, ImageOps


def _noise(rng, size, dx, dy):
    """Smooth value noise with independent horizontal and vertical wavelengths."""
    width, height = size
    lattice = (max(2, round(height / max(1, dy))), max(2, round(width / max(1, dx))))
    values = rng.standard_normal(lattice, dtype=np.float32)
    return np.asarray(Image.fromarray(values).resize(size, Image.Resampling.BICUBIC))


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def _sky(rng, width, height, unit, sun):
    size = width, height
    x = (np.arange(width, dtype=np.float32) - sun) / unit
    altitude = (height - np.arange(height, dtype=np.float32)[:, None]) / unit
    distance = np.hypot(x, altitude - .192)
    shade = _smooth((altitude - .012) / .43)
    sky = 230 - shade * 165 + 7 * np.exp(-3 * distance)
    whorls = _noise(rng, size, .23 * unit, .079 * unit)
    wisps = _noise(rng, size, .058 * unit, .018 * unit)
    fray = _noise(rng, size, .021 * unit, .006 * unit)
    cloud = whorls + .48 * wisps + .23 * fray
    # Keep crisp banks of shadow, with a pale edge towards the sun.
    sky += 24 * whorls + 14 * wisps
    sky += _smooth((cloud - .18) * 3) * 53
    sky -= _smooth((-cloud - .3) * 2) * 60
    # A rim of darker sky keeps the disc legible even through bright cirrus.
    sky = np.minimum(sky, 124 + 115 * _smooth((np.abs(x) - .105) / .31)
                     + 114 * _smooth((.153 - altitude) / .126) + 31 * wisps)
    sky[distance < .109] = 255
    low = _noise(rng, size, .14 * unit, .008 * unit) + .24 * fray
    veil = _smooth((low - .55) * 5) * _smooth((.176 - altitude) * 21)
    sky -= veil * 112
    return sky


def _water(rng, width, height, unit, sun):
    size = width, height
    depth = np.arange(height, dtype=np.float32)[:, None] / height
    x = np.arange(width, dtype=np.float32) - sun
    # Cross-fade ripple sizes in perspective. Close crests span broad, dark troughs.
    swell = _noise(rng, size, unit * .31, unit * .065)
    chop = _noise(rng, size, unit * .11, unit * .018)
    ripples = _noise(rng, size, unit * .042, unit * .005)
    glints = _noise(rng, size, unit * .015, unit * .003)
    field = (chop * (.55 + .38 * depth) + ripples * (1.12 - .82 * depth)
             + .65 * swell * depth + glints * (.58 - .48 * depth))
    # Broken reflection. Flat patches face the light, wave fronts remain dark.
    offset = np.abs(x / unit + .05 * swell * depth)
    path = np.exp(-np.square(offset / (.06 + .18 * depth)))
    light = field + path * (1.95 - .45 * depth) - 1.08 * depth
    water = 26 + 155 * _smooth((light + .25) * 2.4)
    water += 58 * _smooth(light * 1.2) + 28 * path - 25 * depth
    crest = np.gradient(field, axis=0) * unit
    foam = _smooth((-crest - 29) / 32) * _smooth((field + .12) * 2)
    water += foam * (255 - water)
    water[:max(1, round(unit * .005))] = np.where(path[:1] > .65, 255, 45)
    return water


def _shore(draw, rng, width, horizon, unit, center):
    """A distant headland, with a lighthouse on the last outcrop."""
    sign, origin = (1, 0) if center else (-1, width)
    tower = origin + sign * .142 * unit

    def shape(points, shade=8):
        draw.polygon([(round(tower + x * unit), round(horizon - y * unit)) for x, y in points], shade)

    for level, shade, length in [(.093, 143, .47), (.062, 8, .37)]:
        # Stop short of the reflection on narrow mobile frames.
        length *= min(1, .26 * width / (.47 * unit))
        n = max(8, round(length * unit))
        t = np.linspace(0, 1, n)
        noise = _noise(rng, (n, 1), .042 * unit, 1)[0]
        ridge = (1 - t ** 2) * (level * (1 - .38 * t) + .013 * noise)
        ridge += rng.uniform(-.004, .004, n)
        if shade == 8:
            ridge = np.maximum(ridge, .068 - np.abs(t * length - .142) * .42)
        rocks = [(round(origin + sign * a * unit * length), round(horizon - b * unit))
                 for a, b in zip(t, ridge)]
        draw.polygon([(origin, horizon), *rocks, (rocks[-1][0], horizon)], shade)
    shape([(-.025, .05), (-.015, .177), (.015, .177), (.025, .05)])
    shape([(0, .17), (.011 * sign, .17), (.017 * sign, .08), (.002 * sign, .08)], 237)
    shape([(-.025, .176), (.025, .176), (.019, .165), (-.019, .165)])
    shape([(-.016, .176), (-.016, .203), (.016, .203), (.016, .176)])
    shape([(-.009, .182), (-.009, .198), (.009, .198), (.009, .182)], 255)
    shape([(-.023, .203), (0, .218), (.023, .203)])
    shape([(-.002, .209), (0, .236), (.002, .209)])
    for level in (.097, .14):
        shape([(.006 * sign, level), (.006 * sign, level + .009), (0, level + .009), (0, level)])
    # The keeper's low cottage follows the slope of the rock.
    house = [(.018, .061), (.018, .083), (.032, .097), (.078, .097), (.091, .084), (.091, .047)]
    shape([(-sign * a, b) for a, b in house])
    gable = [(.028, .066), (.028, .085), (.037, .092), (.046, .085), (.046, .066)]
    shape([(-sign * a, b) for a, b in gable], 202)


def _gulls(draw, sun, horizon, unit):
    """Three small silhouettes breaking up the sky at different depths."""
    outline = [(-1, -.08), (-.5, -.18), (-.15, -.1), (0, .04), (.46, -.21), (1, -.23),
               (.55, -.12), (.16, .12), (0, .27), (-.35, -.01), (-.57, -.074)]
    for dx, dy, scale, tilt in ((-.211, .172, .041, -.28), (-.142, .208, .027, .22), (-.073, .182, .021, .02)):
        draw.polygon([(round(sun + (dx + x * scale) * unit),
                       round(horizon + ((y + tilt * x) * scale - dy) * unit)) for x, y in outline], 0)


def sea_scene(width: int = 640, height: int = 360, seed: int = 7,
              horizon: float = .57, focus: str = "right") -> Image.Image:
    """Render luminance before dithering. Focus leaves the opposite side open for type."""
    if any(type(v) is not int or not 16 <= v <= 4096 for v in (width, height)):
        raise ValueError("Sea scene dimensions must be integers from 16 to 4096.")
    if type(seed) is not int or seed < 0:
        raise ValueError("The sea seed must be a nonnegative integer.")
    if focus not in {"left", "right", "center"}:
        raise ValueError("Choose left, right or center for sea focus.")
    if not isinstance(horizon, (int, float)) or not math.isfinite(horizon) or not .2 <= horizon <= .8:
        raise ValueError("The horizon fraction must be between .2 and .8.")
    rng = np.random.default_rng(seed)
    line = round(height * horizon)
    center = focus == "center"
    unit = min(height, width * .74, line * 2.75)
    sun = width * (.50 if center else .735)
    plate = np.vstack((_sky(rng, width, line, unit, sun),
                       _water(rng, width, height - line, unit, sun)))
    scene = Image.fromarray(np.clip(plate, 0, 255).astype(np.uint8))
    draw = ImageDraw.Draw(scene)
    _shore(draw, rng, width, line, unit, center)
    _gulls(draw, sun, line, unit)
    if center:
        return scene
    falloff = _smooth((np.arange(width, dtype=np.float32) / width - .16) / .51)
    scene = Image.fromarray((255 - (255 - np.asarray(scene)) * falloff).astype(np.uint8))
    return ImageOps.mirror(scene) if focus == "left" else scene
