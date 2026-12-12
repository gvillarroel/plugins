#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26"]
# ///
"""Encode a cyclic logical ink grid to an opaque MP4 or a straight-alpha MOV."""
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile

import numpy as np


def choose_ink(ink, paper):
    """Use the primary colorset1 red whenever it reads on the destination surface."""
    def luminance(token):
        channels = (int(token[i:i+2], 16) / 255 for i in (1, 3, 5))
        return sum(weight * (c / 12.92 if c <= .04045 else ((c + .055)/1.055)**2.4)
                   for c, weight in zip(channels, (.2126, .7152, .0722)))

    path = Path(__file__).resolve().parents[1] / "assets/palettes/colorsets.json"
    palettes = json.loads(path.read_text(encoding="utf8"))["colorsets"]
    requested = {paper} if ink is None else {ink, paper}
    palette = next((key for key in ("colorset1", "colorset2")
                    if requested <= set(palettes[key]["allowed"])), None)
    if not palette:
        raise ValueError("Use exact ink and paper tokens from the same colorset.")

    def contrast(color):
        low, high = sorted((luminance(color), luminance(paper)))
        return (high + .05) / (low + .05)

    if ink is None:
        red = palettes["colorset1"]["roles"]["primary"]
        ink = red if contrast(red) >= 3 else max(("#000000", "#ffffff"), key=contrast)
    if contrast(ink) < 3:
        raise ValueError("Choose ink and paper with at least 3:1 contrast.")
    return ink, palette


def _encode(path, draw, width, height, cell, fps, frames, ink, paper, alpha):
    rows, cols = height // cell, width // cell
    # Keep the same RGB on both sides of a transparent edge for straight alpha.
    palette = (bytes.fromhex(ink[1:] + "00" + ink[1:] + "ff") if alpha
               else bytes.fromhex(paper[1:] + ink[1:]))
    table = np.frombuffer(palette, dtype=np.uint8).reshape(2, -1)
    fmt = "rgba" if alpha else "rgb24"
    codec = (["-c:v", "qtrle", "-pix_fmt", "argb"] if alpha else
             # Avoid adaptive quantization softening isolated one-cell crests.
             ["-c:v", "libx264", "-preset", "veryfast", "-qp", "1", "-pix_fmt", "yuv420p"])
    # Send only the logical pixels over the pipe. Enlarge in RGB before chroma subsampling.
    filters = f"scale={width}:{height}:flags=neighbor,format={fmt},setsar=1"
    if not alpha:
        # Declare the same matrix at conversion and playback to keep the brand ink stable.
        filters += ",scale=iw:ih:flags=neighbor+accurate_rnd:out_color_matrix=bt709,format=yuv420p"
        codec += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-f", "rawvideo",
               "-pixel_format", fmt, "-video_size", f"{cols}x{rows}", "-framerate", str(fps),
               "-i", "pipe:0", "-an", "-vf", filters, *codec, "-movflags", "+faststart", str(path)]
    minimum, maximum, changed, total, peak = rows * cols, 0, 0, 0, 0
    with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        for i in range(frames):
            # Frame 'frames' would duplicate phase 0 at the loop boundary.
            grid = draw(i / frames)
            if (not isinstance(grid, np.ndarray) or grid.dtype != np.bool_
                    or grid.shape != (rows, cols)):
                raise ValueError(f"Frame {i} must be a boolean array of shape {(rows, cols)}.")
            count = int(np.count_nonzero(grid))
            minimum, maximum = min(minimum, count), max(maximum, count)
            if i == 0:
                first = grid.copy()
            else:
                step = int(np.count_nonzero(grid != previous))
                changed += int(step > 0)
                peak = max(peak, step)
                total += step
            previous = grid.copy()
            proc.stdin.write(table.take(grid, axis=0).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise ValueError("FFmpeg could not encode the ink animation.")
    if not changed:
        raise ValueError("All frames are identical. Check the motion clock.")
    area = rows * cols
    return dict(coverage_min=minimum / area, coverage_max=maximum / area, changed_steps=changed,
                change_mean=total / ((frames - 1) * area), change_max=peak / area,
                closing_change=int(np.count_nonzero(first != previous)) / area)


def export_movie(output: Path, draw, *, width: int, height: int, cell: int, fps: int,
                 seconds: float, ink: str | None = None, paper: str = "#ffffff") -> dict:
    """Render one cycle. Coverage and step changes are fractions of the logical grid."""
    target = Path(output).absolute()
    suffix = target.suffix.lower()
    alpha = suffix == ".mov"
    if suffix not in (".mov", ".mp4") or target.exists() or target.is_symlink():
        raise ValueError("Choose an unused .mp4 or .mov path.")
    if (any(type(v) is not int or v < 1 for v in (width, height, cell, fps))
            or width % cell or height % cell or (not alpha and (width % 2 or height % 2))):
        raise ValueError("Use positive whole dimensions, cell and fps, whole cells and even MP4 dimensions.")
    if type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Duration must be positive and finite.")
    frames = math.ceil(Fraction(str(seconds)) * fps)
    if frames < 2:
        raise ValueError("An animation needs at least two frames.")
    colors = (paper,) if ink is None else (ink, paper)
    if any(not isinstance(c, str) or not re.fullmatch("#[0-9a-fA-F]{6}", c) for c in colors):
        raise ValueError("Use #RRGGBB tokens for ink and paper.")
    if ink is None:
        ink, _ = choose_ink(None, paper.lower())
    if not alpha and ink.lower() == paper.lower():
        raise ValueError("Choose distinct ink and paper colors.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".ink-") as staging:
        movie = Path(staging) / ("loop" + suffix)
        metrics = _encode(movie, draw, width, height, cell, fps, frames, ink, paper, alpha)
        streams = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", str(movie)
        ]))["streams"]
        if len(streams) != 1:
            raise ValueError("Expected exactly one video track.")
        stream = streams[0]
        expected = ("qtrle", "argb") if alpha else ("h264", "yuv420p")
        if (stream["codec_type"] != "video" or (stream["codec_name"], stream["pix_fmt"]) != expected
                or (stream["width"], stream["height"]) != (width, height)
                or int(stream["nb_read_frames"]) != frames or Fraction(stream["avg_frame_rate"]) != fps
                or Fraction(stream["time_base"]) * int(stream["duration_ts"]) != Fraction(frames, fps)):
            raise ValueError("The encoded movie does not match its requested dimensions, codec or clock.")
        with movie.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        # Publish atomically and never replace another job's output.
        if os.name == "nt":
            os.rename(movie, target)
        else:
            os.link(movie, target)
    return dict(codec=expected[0], pixel_format=expected[1], alpha=alpha, width=width, height=height,
                cell=cell, fps=fps, frames=frames, duration=frames / fps, ink=ink,
                paper="transparent" if alpha else paper, output_sha256=digest, **metrics)
