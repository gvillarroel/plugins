"""Select distinguishable categorical paints from a bundled colorset contract.

Shared by the portable D3 and Three.js producers. Run tools/sync_palette_policy.py
after editing the canonical copy in diagram-studio/skills/d3/scripts.
"""
from math import dist

MIN_CONTRAST = 3.0
# Editorial separation target for thin or moving marks, not an accessibility guarantee.
MIN_DISTANCE = .18


def _linear(hex_color):
    rgb = (int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return tuple(v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb)


def contrast(a, b):
    def luminance(color):
        r, g, b = _linear(color)
        return .2126*r + .7152*g + .0722*b
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + .05) / (lo + .05)


def _oklab(color):
    r, g, b = _linear(color)
    l = (.4122214708*r + .5363325363*g + .0514459929*b) ** (1/3)
    m = (.2119034982*r + .6806995451*g + .1073969566*b) ** (1/3)
    s = (.0883024619*r + .2817188376*g + .6299787005*b) ** (1/3)
    return (.2104542553*l + .793617785*m - .0040720468*s,
            1.9779984951*l - 2.428592205*m + .4505937099*s,
            .0259040371*l + .7827717662*m - .808675766*s)


def _category_order(contract, canvas):
    return [paint for paint in dict.fromkeys(contract["solidSequence"])
            if paint.lower() != canvas.lower()]


def _paints(contract, backgrounds):
    roles = contract["roles"]
    if "secondary" not in roles:
        # Preserve the alternating order. Never silently skip the light side
        # of the scale in order to pack more dark tones into a basic palette.
        readable = []
        for color in _category_order(contract, backgrounds[0]):
            if (any(contrast(color, bg) < MIN_CONTRAST for bg in backgrounds)
                    or any(dist(_oklab(color), _oklab(old)) < MIN_DISTANCE for old in readable)):
                break
            readable.append(color)
        return readable
    # Keep focus red. Reserve near-black for labels and avoid pale or alert fills.
    candidates = [roles["primary"]]
    candidates.extend(roles[key] for key in ("secondary", "positive", "special", "tertiary", "secondaryDark")
                      if key in roles)
    candidates.extend((roles.get("secondaryHighlight", "#696969"), roles["ink"], roles["inkDark"]))
    accepted = []
    for color in candidates:
        if color not in contract["allowed"] or any(contrast(color, bg) < MIN_CONTRAST for bg in backgrounds):
            continue
        if all(dist(_oklab(color), _oklab(previous)) >= MIN_DISTANCE for previous in accepted):
            accepted.append(color)
    return accepted


def resolve_palette(requested, palettes, count, *, backgrounds=None):
    """Count simultaneous identities, never samples or frames. Keep explicit pins."""
    if requested is None:
        requested = "auto"
    if requested not in ("auto", "colorset1", "colorset2"):
        raise ValueError("Choose auto, colorset1 or colorset2.")
    if type(count) is not int or count < 1:
        raise ValueError("Expected at least one color identity.")
    bases = backgrounds or [palettes["colorset1"]["roles"]["surface"]]
    basic = _paints(palettes["colorset1"], bases)
    extended = _paints(palettes["colorset2"], bases)
    selected = requested
    if requested == "auto":
        use_extra = count > len(basic) and len(extended) > len(basic)
        selected = "colorset2" if use_extra else "colorset1"
        reason = "more-distinct-paints" if use_extra else "basic-sufficient" if count <= len(basic) else "no-improvement"
    else:
        reason = "explicit"
    readable = basic if selected == "colorset1" else extended
    colors = readable
    if requested == "colorset1" or (reason == "no-improvement" and readable):
        # Keep alternating when a pin or a lack of better options requires
        # additional cues such as a casing, shape or direct label.
        colors = _category_order(palettes[selected], bases[0])
    if not colors:
        raise ValueError("No readable paint on this background. Change the backing or add a contrasting surface.")
    return dict(requested=requested, selected=selected, reason=reason, identities=count,
                capacity=len(readable), basicCapacity=len(basic), needsCues=count > len(readable),
                cycleLength=len(colors),
                colors=[colors[i % len(colors)] for i in range(count)])
