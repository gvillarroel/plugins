"""Export a seekable Line World overlay as a lossless ARGB MOV or RGBA PNG."""
import base64
from fractions import Fraction
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

from PIL import Image


FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]


def _images(page, times):
    # Limit the number of frames and size of each Playwright round trip.
    offset = 0
    while offset < len(times):
        encoded = page.evaluate("""times => {
            const batch = [];
            let bytes = 0;
            for (const t of times) {
                window.insertPlayer.draw(t);
                const png = window.insertCanvas.toDataURL("image/png").split(",")[1];
                batch.push(png);
                bytes += png.length;
                if (bytes >= 2*1024*1024) break;
            }
            return batch;
        }""", times[offset:offset + 8])
        if not encoded:
            raise ValueError("The canvas returned no insert frames.")
        for png in encoded:
            yield base64.b64decode(png, validate=True)
        offset += len(encoded)


def _inspect(png, size, *, require_plate):
    with Image.open(io.BytesIO(png)) as image:
        if image.format != "PNG" or image.mode != "RGBA" or image.size != size:
            raise ValueError("Expected an RGBA PNG at the requested canvas size.")
        alpha = image.getchannel("A")
        low, high = alpha.getextrema()
        if require_plate and (low != 0 or high == 0):
            raise ValueError("The reading pose must contain visible ink and transparent pixels.")
        return {"rgba_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
                "alpha_range": [low, high], "ink_bounds": alpha.getbbox()}


def _clock(hold, duration, fps):
    frames = math.ceil(Fraction(str(duration)) * fps)
    samples = {0, min(frames - 1, int(frames * .6)), frames - 1}
    # Keep integer/rational arithmetic through the cut. JavaScript only
    # receives a floating point time for drawing the chosen frame.
    times = [float(i / fps) for i in range(frames)]
    filters = ["format=argb"]
    if hold is not None:
        if (not isinstance(hold, list) or len(hold) != 2 or
                not all(type(t) in (int, float) and math.isfinite(t) for t in hold)
                or not 0 <= hold[0] <= hold[1] <= duration):
            raise ValueError("An insert hold must be an ordered interval within its duration.")
        start = math.ceil(Fraction(str(hold[0])) * fps)
        end = min(frames - 1, math.floor(Fraction(str(hold[1])) * fps))
        if end > start:
            # Retain the first settled frame. Duplicate after PNG decoding and
            # pixel conversion, with the next moving frame on its original tick.
            del times[start+1:end+1]
            samples.update(i for i in (start-1, start, (start+end)//2, end, end+1) if 0 <= i < frames)
            if end == frames - 1:
                filters.append(f"tpad=stop_mode=clone:stop={end-start}")
            else:
                filters.extend([f"setpts=N+{end-start}*gte(N\\,{start+1})", f"fps={fps}"])
    return frames, times, ",".join(filters), sorted(samples)


def _encode(page, movie, times, filters, fps):
    timescale = fps.numerator * (1000 if fps.denominator == 1 else 1)
    command = [*FFMPEG, "-framerate", str(fps), "-f", "image2pipe", "-c:v", "png",
               "-i", "pipe:0", "-vf", filters, "-an", "-c:v", "qtrle", "-pix_fmt", "argb",
               "-fps_mode", "passthrough", "-movie_timescale", str(timescale), str(movie)]
    with tempfile.TemporaryFile() as log, subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log) as worker:
        try:
            for png in _images(page, times):
                worker.stdin.write(png)
            worker.stdin.close()
        except BrokenPipeError:
            pass
        except BaseException:
            worker.kill()
            raise
        if worker.wait():
            log.seek(0)
            raise ValueError("Cannot encode the insert: " + log.read().decode("utf-8", "replace").strip())


def _verify(page, path, size, fps, frames, samples):
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_name,pix_fmt,width,height,time_base,avg_frame_rate,duration_ts,nb_frames:packet=pts",
        "-of", "json", str(path)]))
    streams = probe["streams"]
    if len(streams) != 1 or streams[0]["codec_name"] != "qtrle" or streams[0]["pix_fmt"] != "argb":
        raise ValueError("Expected one QuickTime Animation track with alpha.")
    video = streams[0]
    tick = Fraction(video["time_base"]) * fps
    if ((video["width"], video["height"]) != size or Fraction(video["avg_frame_rate"]) != fps
            or int(video["nb_frames"]) != frames or int(video["duration_ts"]) * tick != frames
            or len(probe["packets"]) != frames
            or any(int(p["pts"]) * tick != i for i, p in enumerate(probe["packets"]))):
        raise ValueError("The exported overlay dimensions or frame clock changed.")

    # Decode all packets and compare the RGBA bytes on both sides of each hold
    # with independent redraws. A stale hold hint must never hide an animation.
    select = "select=" + "+".join(f"eq(n\\,{i})" for i in samples)
    hashes = subprocess.check_output([*FFMPEG, "-i", str(path), "-map", "0:v:0", "-vf", select,
                                      "-fps_mode", "passthrough", "-pix_fmt", "rgba", "-hash", "sha256",
                                      "-f", "framehash", "-"], text=True)
    actual = [line.rsplit(",", 1)[1].strip() for line in hashes.splitlines() if not line.startswith("#")]
    if len(actual) != len(samples):
        raise ValueError("Could not decode every insert verification sample.")
    proof = []
    for i, raw, hash_value in zip(samples, _images(page, [float(i / fps) for i in samples]), actual, strict=True):
        check = _inspect(raw, size, require_plate=i == int(frames * .6))
        if check["rgba_sha256"] != hash_value:
            raise ValueError(f"RGBA pixels differ from the live template at frame {i}.")
        proof.append({"frame": i, **check})
    return {"continuous_pts": True, "lossless_rgba": True, "samples": proof}


def export(page, target: Path, *, width: int, height: int, fps: int | Fraction, duration: float) -> dict:
    """Publish a verified overlay without replacing any existing file."""
    target = Path(target).absolute()
    kind = target.suffix.lower()
    if kind not in (".mov", ".png"):
        raise ValueError("Use .mov for animation or .png for a single pose.")
    if target.exists() or target.is_symlink():
        raise ValueError(f"Choose an unused insert output path: {target}")
    if (any(type(v) is not int or v <= 0 for v in (width, height))
            or type(fps) not in (int, Fraction) or fps <= 0
            or type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0):
        raise ValueError("Expected positive dimensions, fps and duration.")
    size = width, height
    w, h, hold = page.evaluate("() => [insertCanvas.width, insertCanvas.height, insertPlayer.hold ?? null]")
    if (w, h) != size:
        raise ValueError("The insert canvas and requested resolution differ.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".insert-") as folder:
        output = Path(folder) / ("overlay" + kind)
        if kind == ".png":
            at = duration * .6
            output.write_bytes(next(_images(page, [at])))
            proof = _inspect(output.read_bytes(), size, require_plate=True)
            report = dict(codec="png", frames=1, captures=1, held_frames=0, at_s=at, verification=proof)
        else:
            frames, times, filters, samples = _clock(hold, duration, fps)
            _encode(page, output, times, filters, fps)
            proof = _verify(page, output, size, fps, frames, samples)
            report = dict(codec="qtrle", frames=frames, fps=int(fps) if fps.denominator == 1 else str(fps),
                          duration_s=float(frames / fps),
                          captures=len(times), held_frames=frames-len(times), verification=proof)
        with output.open("rb") as stream:
            report.update(width=width, height=height, alpha=True, output_sha256=hashlib.file_digest(stream, "sha256").hexdigest())
        if os.name == "nt":
            os.rename(output, target)
        else:
            os.link(output, target)
    return report
