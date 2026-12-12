"""Place transparent PNGs and straight-alpha QuickTime Animation inserts in one encoding pass."""
import argparse
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile


INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-i"]
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
COPY_AUDIO = {"aac", "alac", "mp3", "ac3", "eac3", "opus", "flac"}


def run(command):
    result = subprocess.run(command, capture_output=True)
    if result.returncode or result.stderr.strip():
        message = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"{command[0]} failed: {message or result.returncode}")
    return result.stdout


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def streams_of(path):
    return json.loads(run(["ffprobe", "-v", "error", *INPUT, str(path),
                           "-show_streams", "-of", "json"]))["streams"]


def display_picture(picture, path):
    """Match the canvas to upright, square display pixels without cropping."""
    rotation = next((s["rotation"] for s in picture.get("side_data_list", []) if "rotation" in s), 0)
    if rotation % 90:
        raise ValueError(f"Apply the {rotation} degree rotation in {path.name} before adding inserts.")
    aspect = picture.get("sample_aspect_ratio", "1:1")
    if aspect in {"N/A", "0:1"}:
        aspect = "1:1"
    try:
        ratio = Fraction(aspect.replace(":", "/"))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Invalid pixel aspect ratio in {path.name}.") from exc
    if ratio <= 0:
        raise ValueError(f"Invalid pixel aspect ratio in {path.name}.")
    width, height = picture["width"], picture["height"]
    source = dict(width=width, height=height, rotation_degrees=rotation, sample_aspect_ratio=aspect)
    display_ratio = width * ratio / height
    if ratio != 1:
        # Pixel aspect is expressed on the stored horizontal axis. Normalize
        # that dimension to the nearest even pixel before swapping axes.
        width = 2 * round(width * ratio / 2)
    if rotation % 180:
        width, height = height, width
        display_ratio = 1 / display_ratio
    if min(width, height) < 2 or width % 2 or height % 2:
        raise ValueError("Use even video dimensions.")
    return dict(picture, width=width, height=height, source_picture=source, display_ratio=display_ratio)


def inspect(path, *, decoded=False, streams=None, source=False):
    probe = ["ffprobe", "-v", "error", *INPUT, str(path)]
    if streams is None:
        streams = streams_of(path)
    video = [s for s in streams if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]]
    if len(video) != 1:
        raise ValueError(f"Expected one video track in {path.name}.")
    picture = video[0]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if source:
        picture = display_picture(picture, path)
    elif (picture.get("sample_aspect_ratio", "1:1") not in {"1:1", "N/A"}
          or any(s.get("rotation", 0) for s in picture.get("side_data_list", []))):
        raise ValueError(f"Use square pixels and bake any rotation first in {path.name}.")
    try:
        rate = Fraction(picture["avg_frame_rate"])
        step = 1 / (rate * Fraction(picture["time_base"]))
        count = int(picture["nb_frames"])
    except (ValueError, ZeroDivisionError, KeyError) as exc:
        raise ValueError(f"Missing frame clock in {path.name}.") from exc
    if rate <= 0 or count < 1 or picture.get("start_pts") != 0:
        raise ValueError(f"Expected video starting at zero in {path.name}.")
    # Packet order may differ from presentation order. Decode the delivered
    # file in presentation order to catch dropped frames and damaged output.
    entry = "frame=best_effort_timestamp" if decoded else "packet=pts"
    times = run([*probe, "-select_streams", str(picture["index"]), "-show_entries", entry, "-of", "csv=p=0"])
    pts = [int(row.split(b",", 1)[0]) for row in times.splitlines() if row.strip()]
    if not decoded:
        pts.sort()
    if len(pts) != count or any(abs(value - i * step) >= 1 for i, value in enumerate(pts)):
        raise ValueError(f"Use a continuous constant frame rate in {path.name}.")
    return picture, audio, rate, count


def audio_hash(path, track):
    return run([*FFMPEG, *INPUT, str(path), "-map", f"0:a:{track}", "-c:a", "copy",
                "-f", "streamhash", "-hash", "sha256", "-"])


def verify_audio(source, movie, original, actual):
    if len(original) != len(actual):
        raise ValueError("Audio track count changed.")
    results = []
    for index, (before, after) in enumerate(zip(original, actual)):
        copy = before["codec_name"] in COPY_AUDIO
        if (after["codec_name"] != (before["codec_name"] if copy else "aac")
                or after["channels"] != before["channels"]):
            raise ValueError(f"Audio format changed unexpectedly on track {index}.")
        tolerance = .002 if copy else .05
        for field in ("duration", "start_time"):
            if abs(Fraction(before[field]) - Fraction(after[field])) > tolerance:
                raise ValueError(f"Audio {field} changed on track {index}.")
        if copy and audio_hash(source, index) != audio_hash(movie, index):
            raise ValueError(f"Audio packets changed on track {index}.")
        results.append(dict(codec=after["codec_name"], mode="copy" if copy else "encode", packets_verified=copy))
    return results


def subtitle_tracks(path, streams):
    """Fingerprint timed packets per track, independent of container indices."""
    tracks = [s for s in streams if s["codec_type"] == "subtitle"]
    if not tracks:
        return []
    packets = json.loads(run(["ffprobe", "-v", "error", *INPUT, str(path), "-select_streams", "s",
                              "-show_entries", "packet=stream_index,pts,duration,data_hash",
                              "-show_data_hash", "sha256", "-of", "json"]))["packets"]
    hashes = {s["index"]: hashlib.sha256() for s in tracks}
    ticks = {s["index"]: Fraction(s["time_base"]) for s in tracks}
    counts = dict.fromkeys(hashes, 0)
    for packet in packets:
        index = packet["stream_index"]
        if not {"pts", "duration", "data_hash"} <= packet.keys():
            raise ValueError("Cannot verify the timing and content of the subtitle track.")
        at = int(packet["pts"]) * ticks[index]
        duration = int(packet["duration"]) * ticks[index]
        hashes[index].update(f"{at} {duration} {packet['data_hash']}\n".encode("ascii"))
        counts[index] += 1
    return [dict(codec=s["codec_name"], language=s.get("tags", {}).get("language", "und"),
                 default=bool(s["disposition"]["default"]), forced=bool(s["disposition"]["forced"]),
                 packets=counts[s["index"]], timed_packets_sha256=hashes[s["index"]].hexdigest())
            for s in tracks]


@dataclass(frozen=True)
class Layer:
    path: Path
    stream: dict
    start: int
    end: int
    sha256: str


def frame_at(value, rate, label):
    """Accept an exact source frame, seconds, or an editor's [hh:]mm:ss.sss."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]+f", value):
        return int(value[:-1])
    try:
        if isinstance(value, str) and ":" in value:
            clock = re.fullmatch(r"(?:([0-9]+):)?([0-5]?[0-9]):([0-5][0-9](?:[.,][0-9]+)?)", value)
            if not clock:
                raise ValueError
            hours, minutes, seconds = clock.groups()
            offset = int(hours or "0")*3600 + int(minutes)*60 + Fraction(seconds.replace(",", "."))
        else:
            offset = Fraction(str(value))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"{label} requires seconds, [hh:]mm:ss.sss or a frame such as 48f.") from exc
    if offset < 0:
        raise ValueError(f"{label} cannot be negative.")
    tick = offset * rate
    # JSON producers often serialize frame / fps as a rounded floating number.
    if isinstance(value, float) and abs(tick - round(tick)) < Fraction(1, 10**9):
        return round(tick)
    return math.ceil(tick)


def inspect_png(path):
    """Decode just one still. Never treat numbered names as image sequences."""
    # The PNG pipe demuxer silently freezes an animated PNG on its cover.
    # In an APNG the animation control chunk must precede the first IDAT.
    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"Not a PNG file: {path.name}.")
        while True:
            header = stream.read(8)
            if len(header) != 8:
                raise ValueError(f"Incomplete PNG in {path.name}.")
            if header[4:] == b"acTL":
                raise ValueError(f"Use a still PNG or export {path.name} as a transparent MOV.")
            if header[4:] == b"IDAT":
                break
            stream.seek(int.from_bytes(header[:4], "big") + 4, os.SEEK_CUR)
    probe = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", "png_pipe",
             "-i", str(path), "-count_frames", "-show_streams", "-of", "json"]
    streams = json.loads(run(probe))["streams"]
    if len(streams) != 1 or streams[0].get("nb_read_frames") != "1":
        raise ValueError(f"Expected one PNG frame in {path.name}.")
    art = streams[0]
    if (art["codec_name"] != "png" or
            art["pix_fmt"] not in {"rgba", "rgba64be", "ya8", "ya16be", "pal8"}):
        raise ValueError(f"Use a transparent PNG with an alpha channel in {path.name}.")
    return art


def read_timeline(path):
    path = path.resolve(strict=True)
    entries = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("A timeline requires a nonempty array of {insert, at} entries. Add until for PNG.")
    items = []
    for i, entry in enumerate(entries, 1):
        if not isinstance(entry, dict) or set(entry) not in ({"insert", "at"}, {"insert", "at", "until"}):
            raise ValueError(f"Timeline entry {i} needs insert and at, plus until for a PNG.")
        name = entry["insert"]
        if (not isinstance(name, str) or not name.strip() or Path(name).anchor or ":" in name
                or ".." in Path(name).parts or any(ord(c) < 32 for c in name)):
            raise ValueError(f"Timeline entry {i} requires a relative path under the plan directory.")
        layer = (path.parent / name).resolve(strict=True)
        if not layer.is_relative_to(path.parent):
            raise ValueError(f"Timeline entry {i} is outside the plan directory.")
        if "until" in entry and entry["until"] is None:
            raise ValueError(f"Timeline entry {i} cannot use null for until.")
        items.append((layer, entry["at"], entry.get("until")))
    return items


def plan_layers(items, width, height, rate, frames, *, display_ratio=None):
    layers, seen = [], {}
    for i, (path, at, until) in enumerate(items, 1):
        path = path.resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in {".mov", ".png"}:
            raise ValueError(f"Entry {i} requires a transparent .mov or .png insert.")
        still = path.suffix.lower() == ".png"
        if still != (until is not None):
            raise ValueError(f"Entry {i} needs an exclusive until for PNG only. MOV uses its own duration.")
        start = frame_at(at, rate, f"Entry {i} start")
        if layers and start < layers[-1].end:
            raise ValueError(f"Entry {i} overlaps its predecessor or is out of order at frame {start}.")
        if path not in seen:
            if still:
                art, length = inspect_png(path), None
            else:
                art, sound, insert_rate, count = inspect(path)
                if art["codec_name"] != "qtrle" or art["pix_fmt"] != "argb" or sound:
                    raise ValueError(f"Expected a silent QuickTime Animation MOV with ARGB alpha in {path.name}.")
                length = math.ceil(count * rate / insert_rate)
            # An anamorphic 16:9 frame may become 854x480 after even-pixel
            # rounding. Accept exact display artwork as well as the native canvas.
            if (width * art["height"] != height * art["width"]
                    and Fraction(art["width"], art["height"]) != display_ratio):
                raise ValueError(f"Different aspect ratios for {path.name} and the source. "
                                 "Render the overlay again with inserts.py render --match-video.")
            seen[path] = art, length, digest(path)
        art, length, sha = seen[path]
        end = frame_at(until, rate, f"Entry {i} end") if still else start + length
        if end <= start:
            raise ValueError(f"Entry {i} must cover at least one source frame.")
        if end > frames:
            raise ValueError(f"Entry {i} ends at frame {end}, beyond the {frames}-frame source.")
        layers.append(Layer(path, art, start, end, sha))
    return layers


def insert_inputs(layers, rate, folder):
    # One demuxer and one decoder per compatible run. Opening every 1080p
    # layer together queues decoded frames from clips that aren't active yet.
    groups, inputs = [], []
    previous = None
    for layer in layers:
        art = layer.stream
        key = (art["width"], art["height"], art["index"], art["time_base"])
        if art["codec_name"] == "png" or Fraction(art["avg_frame_rate"]) != rate:
            key = None
        if key is None or key != previous:
            groups.append([])
        groups[-1].append(layer)
        previous = key
    for i, group in enumerate(groups):
        inputs.extend(["-threads:v", "1", "-thread_queue_size", "2"])
        if group[0].stream["codec_name"] == "png":
            inputs.extend(["-protocol_whitelist", "file", "-framerate", str(rate),
                           "-f", "png_pipe", "-i", str(group[0].path)])
            continue
        if len(group) == 1:
            inputs.extend([*INPUT, str(group[0].path)])
            continue
        playlist = folder / f"strip-{i}.ffconcat"
        lines = ["ffconcat version 1.0"]
        for layer in group:
            name = layer.path.as_posix()
            if any(ord(char) < 32 for char in name):
                raise ValueError("Invalid control character in resolved insert path.")
            # Quote absolute local paths, including apostrophes, for av_get_token.
            lines.append("file 'file:" + name.replace("'", "'\\''") + "'")
        playlist.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
        inputs.extend(["-protocol_whitelist", "file", "-f", "concat", "-safe", "0", "-i", str(playlist)])
    return inputs, groups


def overlay_graph(groups, base, rate):
    # Assemble one continuous strip at the source rate. Gaps are timestamp
    # jumps on the strip, not synthetic 1080p frames or overlapping filters.
    chains, labels, offsets, active = [], [], [], []
    cursor = previous_end = 0
    for i, group in enumerate(groups, 1):
        art = group[0].stream
        filters = []
        for layer in group:
            gap = layer.start - previous_end
            if gap:
                offsets.append(f"+{gap}*gte(N,{cursor})")
            active.append(f"between(n,{layer.start},{layer.end-1})")
            previous_end = layer.end
            cursor += layer.end - layer.start
        still = art["codec_name"] == "png"
        if not still and Fraction(art["avg_frame_rate"]) != rate:
            filters.extend([f"fps=fps={rate}:round=up", f"trim=end_frame={group[0].end - group[0].start}"])
        if (base["width"], base["height"]) != (art["width"], art["height"]):
            # Premultiply while resizing to prevent dark edges.
            filters.extend(["format=gbrap", "premultiply=inplace=1",
                            f"scale={base['width']}:{base['height']}:flags=lanczos",
                            "format=gbrap", "unpremultiply=inplace=1"])
        labels.append(f"[layer{i}]")
        filters.extend(["format=yuva444p", "setsar=1"])
        if still:
            # Scale once. Clone the prepared pose on the destination clock.
            filters.append(f"tpad=stop_mode=clone:stop={group[0].end - group[0].start - 1}")
        chains.append(f"[{i}:{art['index']}]{','.join(filters)}{labels[-1]}")
    join = "" if len(labels) == 1 else f"concat=n={len(labels)}:v=1:a=0,"
    # A tiny averaged mask can erase single pixels and even introduce nonzero
    # samples on an empty HD frame. Test both A>0 and (255-A)>0 at full size.
    def bounds(axis):
        key = "lavfi.bbox." + axis
        return ("metadata=mode=delete,bbox=min_val=0,"
                f"metadata=mode=add:key={key}:value=0,"
                f"metadata=mode=print:key={key}:file=-:direct=1")

    # FFmpeg applies the display matrix to the source before the graph. Correct
    # anamorphic pixels there, leaving the upright artwork and its alpha alone.
    background = f"[0:{base['index']}]"
    if base["source_picture"]["sample_aspect_ratio"] != "1:1":
        chains.append(f"{background}scale={base['width']}:{base['height']}:flags=lanczos,setsar=1[upright]")
        background = "[upright]"
    # Give QA the same PTS as the foreground. Otherwise the mask output
    # runs ahead across gaps and queues full-resolution frames for overlay.
    chains.extend([
        f"{''.join(labels)}{join}settb={1/rate},setpts='N{''.join(offsets)}',split[fg][alpha]",
        f"[alpha]alphaextract,{bounds('w')},negate,{bounds('h')}[mask]",
        f"{background}[fg]overlay=format=yuv444:alpha=straight:eof_action=pass:"
        f"repeatlast=0:enable='{'+'.join(active)}',format=yuv420p[video]",
    ])
    return ";".join(chains)


def read_bound(stream, frame, axis):
    header = stream.readline()
    if not header:
        return None
    pts = re.search(rb"\bpts:\s*(\d+)\b", header)
    key, _, value = stream.readline().strip().partition(b"=")
    if (not pts or int(pts.group(1)) != frame or
            key != b"lavfi.bbox." + axis or not value.isdigit()):
        raise ValueError(f"Unexpected insert coverage data at frame {frame}.")
    return int(value)


def encode(source, layers, movie, base, audio, rate):
    inputs, groups = insert_inputs(layers, rate, movie.parent)
    options = []
    for i, stream in enumerate(audio):
        if stream["codec_name"] in COPY_AUDIO:
            options.extend([f"-c:a:{i}", "copy"])
        else:
            options.extend([f"-c:a:{i}", "aac", f"-b:a:{i}", "256k"])
    # Preserve the foreground and mask clocks across cuts. A new SDR colour
    # matrix on the base video must not restart the entire filter graph.
    command = [*FFMPEG, "-threads:v", "2", "-reinit_filter:v", "0", *INPUT, str(source), *inputs, "-filter_complex_threads", "2",
               "-filter_complex", overlay_graph(groups, base, rate), "-map", "[video]", "-map", "0:a?",
               "-map", "0:s?", "-c:s", "copy", *options, "-fps_mode", "passthrough",
               "-c:v", "libx264", "-crf", "16", "-preset", "fast",
               "-threads:v", "2", "-x264-params", "rc-lookahead=10:sync-lookahead=2",
               "-movflags", "+faststart", str(movie), "-map", "[mask]", "-fps_mode", "passthrough",
               "-threads:v", "1", "-f", "null", "-"]
    # Only the alpha bounds cross the pipe. No full-resolution frames on disk.
    with tempfile.TemporaryFile(dir=movie.parent) as errors, subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=errors) as process:
        try:
            failed = []
            for i, layer in enumerate(layers, 1):
                visible = False
                for frame in range(layer.start, layer.end):
                    ink = read_bound(process.stdout, frame, b"w")
                    clear = read_bound(process.stdout, frame, b"h")
                    if ink is None or clear is None:
                        visible = False
                        break
                    visible |= ink > 0 and clear > 0
                if not visible:
                    failed.append(i)
            if process.stdout.read(1):
                raise ValueError("Extra insert frames on the output clock.")
            code = process.wait()
            errors.seek(0)
            diagnostic = errors.read().decode("utf-8", errors="replace").strip()
            if code or diagnostic:
                raise ValueError(f"ffmpeg failed: {diagnostic or code}")
            if failed:
                raise ValueError(f"Expected visible, transparent inserts at entries {failed}.")
        finally:
            if process.poll() is None:
                process.kill()


def publish(source, destination):
    # Both operations are exclusive. The temporary file is on the target volume.
    if os.name == "nt":
        os.rename(source, destination)
    else:
        os.link(source, destination)


def compose(video, insert=None, at=None, output=None, report=None, *, timeline=None, until=None):
    if timeline is not None:
        if insert is not None or at is not None or until is not None:
            raise ValueError("Use either --timeline or --insert with --at and, for PNG, --until.")
        items = read_timeline(timeline)
    elif insert is not None and at is not None:
        items = [(insert, at, until)]
    else:
        raise ValueError("Supply --timeline or both --insert and --at.")
    video = video.resolve(strict=True)
    if not video.is_file() or output is None:
        raise ValueError("Supply a local MP4/MOV and a destination.")
    if output.suffix.lower() != ".mp4" or (report and report.suffix.lower() != ".json"):
        raise ValueError("Choose a new .mp4 destination and optional .json report.")
    for target in (output, report):
        if target and (target.exists() or target.is_symlink()):
            raise ValueError(f"Refusing to replace {target}.")
    source_streams = streams_of(video)
    base, audio, rate, frames = inspect(video, streams=source_streams, source=True)
    subtitles = subtitle_tracks(video, source_streams)
    width, height = base["width"], base["height"]
    layers = plan_layers(items, width, height, rate, frames, display_ratio=base["display_ratio"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        movie = Path(folder) / "composite.mp4"
        encode(video, layers, movie, base, audio, rate)
        output_streams = streams_of(movie)
        picture, tracks, verified_rate, decoded = inspect(movie, decoded=True, streams=output_streams)
        if subtitle_tracks(movie, output_streams) != subtitles:
            raise ValueError("Subtitle content, timing, language or track selection changed.")
        if ((picture["width"], picture["height"], verified_rate, decoded) != (width, height, rate, frames)
                or picture["codec_name"] != "h264"):
            raise ValueError("The output frame clock, dimensions or codec changed.")
        spans = [dict(insert=layer.path.name, start_frame=layer.start, end_frame_exclusive=layer.end,
                      actual_start_s=float(layer.start / rate), actual_end_s=float(layer.end / rate),
                      insert_sha256=layer.sha256, alpha_verified=True)
                 for layer in layers]
        result = dict(frames=frames, fps=str(rate), width=width, height=height, inserts=spans,
                      duration_s=float(frames / rate), audio=verify_audio(video, movie, audio, tracks),
                      subtitles=subtitles, source_picture=base["source_picture"],
                      video_sha256=digest(video), output_sha256=digest(movie),
                      output=str(output.resolve()), decoded_frames=decoded)
        if timeline is None:
            result.update(spans[0])
        if report:
            report.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=report.parent) as temporary:
                receipt = Path(temporary) / "composition.json"
                receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                identity = receipt.stat()
                publish(receipt, report)
                try:
                    publish(movie, output)
                except BaseException:
                    if report.exists() and os.path.samestat(identity, report.stat()):
                        report.unlink()
                    raise
        else:
            publish(movie, output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "output", "report"):
        parser.add_argument("--" + name, type=Path, required=name != "report")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--insert", type=Path, help="Silent straight-alpha MOV or transparent PNG.")
    selection.add_argument("--timeline", type=Path, help="Ordered JSON entries with insert and at, plus until for PNG.")
    parser.add_argument("--at", help="Start as seconds, [hh:]mm:ss.sss or zero-based source frame, e.g. 48f.")
    parser.add_argument("--until", help="PNG only. Exclusive end on the same clock as --at.")
    args = parser.parse_args()
    try:
        result = compose(**vars(args))
    except (ValueError, OSError, KeyError) as exc:
        parser.exit(2, f"Cannot insert graphic: {exc}\n")
    # Keep piped JSON readable under Windows legacy code pages.
    print(json.dumps(result))


if __name__ == "__main__":
    main()
