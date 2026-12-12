#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "Pillow>=11,<13"]
# ///
"""Build a self-contained Three.js video scene and capture verified frames offline."""
import argparse
import base64
from contextlib import contextmanager
from fractions import Fraction
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
from palette_policy import resolve_palette

ROOT = Path(__file__).resolve().parents[1]
VIDEO = ROOT.parent / "line-world-video"
ASSETS = ROOT / "assets"
VENDOR = ASSETS / "vendor"
sys.path.insert(0, str(VIDEO / "scripts"))
PORTS = {"processor": ("sink", "chip", "board"), "conveyor": ("entry", "reader", "exit")}
SCENES = tuple(PORTS)
SIZES = (360, 720, 1080, 2160)
RATES = (24, 25, 30, 50, 60)
COLORS = ("auto", "colorset1", "colorset2")
PALETTES = json.loads((VIDEO / "assets/palettes/video-colors.json").read_text("utf8"))["colorsets"]


def validate(spec):
    if not isinstance(spec, dict) or set(spec) - {"colorset", "width", "height", "fps"} != {"scene", "duration", "labels"}:
        raise ValueError("Use scene, duration, labels and optionally colorset, width, height and fps.")
    if spec["scene"] not in SCENES or spec.get("colorset", "auto") not in COLORS:
        raise ValueError("Unsupported scene or colorset.")
    if type(spec["duration"]) not in (int, float) or not 2 <= spec["duration"] <= 60:
        raise ValueError("Duration must be 2 to 60 seconds.")
    if "width" in spec or "height" in spec:
        w, h = spec.get("width"), spec.get("height")
        if (type(w) is not int or type(h) is not int or min(w, h) not in SIZES
                or (w != h and 9 * max(w, h) != 16 * min(w, h))):
            raise ValueError("Supply both width and height at 16:9, 9:16 or 1:1 with short edge 360, 720, 1080 or 2160.")
    if type(spec.get("fps", 24)) is not int or spec.get("fps", 24) not in RATES:
        raise ValueError("Choose 24, 25, 30, 50 or 60 fps.")
    labels = ordered_labels(spec)
    if (not isinstance(labels, list) or len(labels) not in (0, 3)
            or any(not isinstance(s, str) or not s.strip() or not s.isprintable() or len(s) > 60 for s in labels)):
        raise ValueError("Supply three short labels or [] for an unlabelled shot.")


def ordered_labels(spec):
    labels = spec["labels"]
    if isinstance(labels, dict):
        ids = PORTS[spec["scene"]]
        if set(labels) != set(ids):
            raise ValueError("Use all three label IDs for this scene: " + ", ".join(ids))
        return [labels[key] for key in ids]
    return labels


def configure(spec, *, size=None, framing=None, fps=None, colorset=None, duration=None, labels=None):
    """Apply only the requested changes, retaining the editable shot's delivery settings."""
    validate(spec)
    w, h = spec.get("width", 1920), spec.get("height", 1080)
    if size is None:
        size = min(w, h)
    if framing is None:
        framing = "square" if w == h else "portrait" if h > w else "landscape"
    if framing not in ("square", "portrait", "landscape") or type(size) is not int or size not in SIZES:
        raise ValueError("Choose a supported frame shape and short edge.")
    long_edge = size * 16 // 9
    result = dict(spec, width=long_edge if framing == "landscape" else size,
                  height=long_edge if framing == "portrait" else size, fps=spec.get("fps", 24))
    for key, value in (("fps", fps), ("colorset", colorset), ("duration", duration), ("labels", labels)):
        if value is not None:
            result[key] = value
    validate(result)
    return result


def palette_decision(spec):
    validate(spec)
    # The heat sink has its own silhouette. The two similar conveyor guides
    # must stay distinct from each other and from the moving package.
    identities = {"processor": ("chip", "board"), "conveyor": ("parcel", "entry", "exit")}[spec["scene"]]
    decision = resolve_palette(spec.get("colorset"), PALETTES, len(identities))
    # Pinning the auto-selected colorset must not change the materials in a revision.
    decision["entities"] = identities
    return decision


def html(spec, width, height):
    spec = dict(spec, width=width, height=height, fps=spec.get("fps", 24))
    decision = palette_decision(spec)
    frames = math.ceil(Fraction(str(spec["duration"])) * spec["fps"])
    playback = dict(spec, colorset=decision["selected"], labels=ordered_labels(spec),
                    portIds=PORTS[spec["scene"]], frames=frames)
    template = ASSETS / "templates"
    colors = PALETTES[decision["selected"]]
    paint = colors["roles"].copy()
    paint["secondary"] = decision["colors"][1]
    if len(decision["colors"]) > 2:
        paint["tertiary"] = decision["colors"][2]
    if not set(paint.values()) <= set(colors["allowed"]):
        raise ValueError("Unexpected paint in the video palette.")

    def encode(filename):
        return base64.b64encode((VENDOR / filename).read_bytes()).decode("ascii")

    source = (template / "shot.html").read_text("utf8")
    slots = {
        "LICENSES": "\n".join((VENDOR / path).read_text("utf8") for path in ("OFL.txt", "THREE-LICENSE.txt")),
        "FONT": encode("open-sans-latin-wght-normal.woff2"),
        "CORE": encode("three.core.min.js"),
        "MODULE": encode("three.module.min.js"),
        "FACTORY": spec["scene"],
        "MODEL": (template / (spec["scene"] + ".js")).read_text("utf8"),
        "PALETTE": json.dumps(paint),
        "SELECTION": json.dumps(decision),
        "SPEC": json.dumps(playback).replace("<", "\\u003c"),
    }
    for name, value in slots.items():
        token = "__" + name + "__"
        if source.count(token) != 1:
            raise ValueError(f"Missing or duplicate template slot {name}")
        source = source.replace(token, value)
    return source


@contextmanager
def browser():
    from playwright.sync_api import sync_playwright
    from inspect_focus import browser_path
    with sync_playwright() as pw:
        # Chromium's accelerated 2D compositor can change a few leader pixels
        # after a seek over WebGL content. Rasterize the export canvas in
        # software, keeping WebGL enabled for the model and exact RGBA checks.
        instance = pw.chromium.launch(executable_path=browser_path(), headless=True,
                                      args=["--disable-accelerated-2d-canvas"])
        try:
            yield instance
        finally:
            instance.close()


def inspect(page, path):
    from PIL import Image
    from insert_export import _images
    page.goto(path.resolve().as_uri() + "?capture=1")
    error = page.evaluate("() => window.ready.then(() => null, error => error.message)")
    if error:
        raise ValueError(error)
    report = page.evaluate("() => window.shot")
    spec = report["spec"]
    w, h, seconds = (spec[k] for k in ("width", "height", "duration"))
    states, samples = [], []
    for fraction in (0, .37, .8, .37, 1):
        time = fraction * seconds
        state = page.evaluate("t => window.renderAt(t)", time)
        occupied = []
        for p in state["ports"]:
            if not (0 < p["x"] < 1 and 0 < p["y"] < 1):
                raise ValueError("A focus port is out of frame.")
            if "label" in p:
                x, y, width, height = p["label"]
                if not (0 < x < x+width < w and 0 < y < y+height < h):
                    raise ValueError("A label would be cut off.")
                if any(x < right and x + width > left and y < bottom and y + height > top
                       for left, top, right, bottom in occupied):
                    raise ValueError("Label boxes overlap. Shorten their copy.")
                occupied.append((x, y, x + width, y + height))
        raw = next(_images(page, [time]))
        with Image.open(io.BytesIO(raw)) as image:
            alpha = image.getchannel("A")
            bounds = alpha.getbbox()
            if (not bounds or alpha.getextrema() != (0, 255) or min(bounds[0], bounds[1],
                    w-bounds[2], h-bounds[3]) < 2 or sum(alpha.histogram()[128:]) < .01*w*h):
                raise ValueError("The transparent scene is blank or touches an edge.")
            samples.append(hashlib.sha256(image.tobytes()).hexdigest())
        states.append(dict(time=time, bounds=bounds, **state))
    if len(set(samples[:3])) != 3 or samples[1] != samples[3] or samples[2] != samples[4]:
        raise ValueError("Check scene motion, deterministic seeking and the reading hold.")
    report.update(samples=states[:3], repeatable=True)
    return report, raw


def encode(movie, target, report):
    spec = report["spec"]
    w, h = spec["width"], spec["height"]
    rate = report["overlay"]["fps"]
    count = report["overlay"]["frames"]
    bg = report["palette"]["surface"]
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", str(movie),
                    "-f", "lavfi", "-i", f"color=c={bg}:s={w}x{h}:r={rate}",
                    "-filter_complex", "[1:v][0:v]overlay=shortest=1:alpha=straight:format=rgb,format=yuv420p",
                    "-an", "-c:v", "libx264", "-crf", "16", "-movflags", "+faststart", str(target)], check=True)
    stream, = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(target)]))["streams"]
    if (stream["codec_name"] != "h264" or int(stream["nb_read_frames"]) != count
            or Fraction(stream["avg_frame_rate"]) != rate or (stream["width"], stream["height"]) != (w, h)):
        raise ValueError("Unexpected video track or frame count.")
    report["mp4"] = dict(decoded_frames=count, fps=rate, background=bg)


def publish(project, spec, width, height, fps, formats):
    from insert_export import export
    dest = project.resolve()
    if dest.is_relative_to(ROOT.parent) or project.is_symlink() or dest.exists():
        raise ValueError("Choose a new project directory outside the installed skills.")
    spec = dict(spec, width=width, height=height, fps=fps)
    source = html(spec, width, height)
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp) / "project"
        work.mkdir()
        (work / "scene.html").write_text(source, "utf8", newline="\n")
        (work / "scene.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2)+"\n", "utf8")
        errors = []
        with browser() as instance:
            page = instance.new_page(offline=True)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            report, png = inspect(page, work / "scene.html")
            (work / "scene.png").write_bytes(png)
            if formats:
                movie = (work if "mov" in formats else Path(tmp)) / "scene.mov"
                report["overlay"] = export(page, movie, width=width, height=height,
                                           fps=fps, duration=spec["duration"])
                if any(report["overlay"][key] != report["clock"][key] for key in ("fps", "frames")):
                    raise ValueError("The preview and encoded frame clocks differ.")
                if "mp4" in formats:
                    encode(movie, work / "scene.mp4", report)
            if errors:
                raise ValueError(errors)
        report["sha256"] = {}
        for f in sorted(work.iterdir()):
            with f.open("rb") as stream:
                report["sha256"][f.name] = hashlib.file_digest(stream, "sha256").hexdigest()
        (work / "receipt.json").write_text(json.dumps(report, indent=2)+"\n", "utf8")
        work.rename(dest)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--scene", choices=SCENES)
    source.add_argument("--data", type=Path, help="Edited scene.json")
    parser.add_argument("--colorset", choices=COLORS)
    shapes = parser.add_mutually_exclusive_group()
    for shape in ("portrait", "square", "landscape"):
        shapes.add_argument("--" + shape, action="store_const", dest="framing", const=shape)
    copy = parser.add_mutually_exclusive_group()
    copy.add_argument("--labels", nargs=3, help="Three labels in model order")
    copy.add_argument("--no-labels", action="store_const", const=[], dest="labels")
    parser.add_argument("--duration", type=float)
    parser.add_argument("--size", type=int, choices=SIZES)
    parser.add_argument("--fps", type=int, choices=RATES)
    parser.add_argument("--render", nargs="+", choices=("mov", "mp4"), default=[])
    args = parser.parse_args()
    path = args.data or ASSETS / "examples" / (args.scene + ".json")
    try:
        spec = configure(json.loads(path.read_text("utf-8-sig")), size=args.size, framing=args.framing,
                         colorset=args.colorset, fps=args.fps, duration=args.duration, labels=args.labels)
        print(publish(args.project, spec, spec["width"], spec["height"], spec["fps"], args.render))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
