"""Join verified from-brief shots on their picture clock, without encoding video."""
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


RATE = 48000
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror"]
LOCAL = ["-protocol_whitelist", "file"]


@dataclass(frozen=True)
class Shot:
    width: int
    height: int
    fps: int
    frames: int
    tick: Fraction
    duration: Fraction
    decode_delay: int
    channels: int
    audio_samples: int

    @property
    def format(self):
        return self.width, self.height, self.fps


def _samples(frame, fps):
    # Round once at a timeline boundary, even when a frame spans fractional samples.
    return round(Fraction(frame * RATE, fps))


def _run(command, stdout=subprocess.PIPE):
    result = subprocess.run(command, stdout=stdout, stderr=subprocess.PIPE)
    if result.returncode or result.stderr.strip():
        error = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"{command[0]} failed while checking the film: {error or result.returncode}")
    return result.stdout


def _inspect(path):
    streams = json.loads(_run(["ffprobe", "-v", "error", *LOCAL, "-f", "mov",
                               "-show_streams", "-of", "json", str(path)]))["streams"]
    if [s["codec_type"] for s in streams] not in (["video"], ["video", "audio"]):
        raise ValueError(f"Expected one picture track followed by optional narration in {path}")
    video = streams[0]
    try:
        frames = int(video.get("nb_frames", 0))
        tick = Fraction(video["time_base"])
        rate = Fraction(video["avg_frame_rate"])
    except (KeyError, ValueError, ZeroDivisionError) as exc:
        raise ValueError(f"Invalid picture clock in {path}") from exc
    if rate.denominator != 1 or not 12 <= rate <= 60:
        raise ValueError(f"Expected an integer rate from 12 to 60 fps in {path}, got {rate}.")
    fps = int(rate)
    width, height = video.get("width", 0), video.get("height", 0)
    duration = video.get("duration_ts", 0) * tick
    if (video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p"
            or width <= 0 or height <= 0 or width % 2 or height % 2
            or video.get("start_pts") != 0 or frames < 1
            # MP4 edit lists can round the overall track to milliseconds.
            or abs(duration - Fraction(frames, fps)) > Fraction(1, 1000)
            or tick <= 0 or (1 / (tick * fps)).denominator != 1):
        raise ValueError(f"Expected an even-sized, constant-rate H.264 yuv420p shot starting at zero in {path}")
    channels = audio_samples = 0
    if len(streams) == 2:
        audio = streams[1]
        channels = audio["channels"]
        audio_samples = audio.get("duration_ts", 0)
        expected = _samples(frames, fps)
        if (audio["codec_name"] != "aac" or channels not in (1, 2)
                or Fraction(audio["time_base"]) != Fraction(1, RATE)
                or int(audio["sample_rate"]) != RATE or audio.get("start_pts") != 0
                or abs(audio_samples - expected) > 96):
            raise ValueError(f"Expected aligned 48 kHz AAC narration in {path}")
        # AAC priming and final padding belong to each shot, never to the next one.
        decoded = _run(["ffprobe", "-v", "error", *LOCAL, "-select_streams", "a:0",
                        "-show_entries", "frame=pts,nb_samples", "-of", "json", str(path)])
        samples = 0
        for block in json.loads(decoded)["frames"]:
            if block.get("pts") != samples:
                raise ValueError(f"Discontinuous narration in {path}")
            samples += block["nb_samples"]
        if not -96 <= samples - expected <= 1120:
            raise ValueError(f"Unexpected decoded narration length in {path}")
    return Shot(width, height, fps, frames, tick, duration, video.get("has_b_frames", 0),
                channels, audio_samples)


def _pictures(path, shot):
    """Decode once and retain a compact checksum per frame, including repeated holds."""
    # A rawvideo output negotiates ONE colour matrix. Without this tag-only
    # filter FFmpeg can rematrix later BT.601 frames to match a BT.709 opener.
    # Inspect the original tags independently before accepting a mixed edit.
    proof = _run([*FFMPEG, *LOCAL, "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
                  "-vf","setparams=colorspace=unknown","-pix_fmt","yuv420p",
                  "-enc_time_base:v", str(shot.tick), "-threads", "1", "-f", "framecrc", "-"])
    checksums = []
    step = int(1 / (shot.tick * shot.fps))
    for row in proof.splitlines():
        if row.startswith(b"#"):
            continue
        _, _, pts, duration, size, checksum, *_ = row.split(b",")
        if (int(pts) != len(checksums) * step or int(duration) != step
                or int(size) != shot.width * shot.height * 3 // 2):
            raise ValueError(f"Unexpected picture timing or dimensions at frame {len(checksums)} in {path}")
        checksums.append(checksum.strip())
    if len(checksums) != shot.frames:
        raise ValueError(f"Decoded {len(checksums)} frames instead of {shot.frames} in {path}")
    return checksums


def _color_labels(path,shot):
    """Read signalled colour properties at each independently decodable picture."""
    tags = ("color_space","color_range","color_transfer","color_primaries")
    info = _run(["ffprobe","-v","error",*LOCAL,"-select_streams","v:0","-skip_frame","nokey",
                 "-show_frames","-show_entries","frame=pts,"+",".join(tags),"-of","json",str(path)])
    return {int(row["pts"]*shot.tick*shot.fps):{k:row[k] for k in tags if k in row and row[k]!="unknown"}
            for row in json.loads(info)["frames"]}


def _check_colors(paths,specs,movie,result):
    originals = {p:_color_labels(p,shot) for p,shot in specs.items()}
    rendered = _color_labels(movie,result)
    offset = 0
    for path in paths:
        for local,labels in originals[path].items():
            frame = offset+local
            if frame not in rendered or any(rendered[frame].get(k)!=v for k,v in labels.items()):
                raise ValueError(f"The assembled film changed the colour information at frame {frame}.")
        offset += specs[path].frames


def _join(paths, specs, channels, movie):
    first = specs[paths[0]]
    fps = first.fps
    timescale = str(math.lcm(RATE, fps))
    # The concat demuxer interprets packet timestamps on the first track's clock.
    # Remux only incompatible clocks, keeping every compressed picture intact.
    tick = first.tick if first.tick >= Fraction(1, 1_000_000) else Fraction(1, fps * 512)
    pictures = {}
    for index, (path, shot) in enumerate(specs.items()):
        pictures[path] = path
        if shot.tick != tick:
            pictures[path] = movie.with_name(f"clock-{index}.mp4")
            _run([*FFMPEG, *LOCAL, "-i", str(path), "-map", "0:v:0", "-c:v", "copy",
                  "-video_track_timescale", str(tick.denominator), "-movie_timescale", timescale,
                  str(pictures[path])])
    manifest = movie.with_suffix(".ffconcat")
    pcm = movie.with_suffix(".f32le")
    lines = ["ffconcat version 1.0"]
    position = previous_us = 0
    with pcm.open("wb", buffering=0) as track:
        for path in paths:
            shot = specs[path]
            position += shot.frames
            # Round cumulative boundaries, avoiding cumulative duration error.
            end_us = round(Fraction(position * 1_000_000, fps))
            escaped = pictures[path].as_posix().replace("'", "'\\''")
            lines.extend([f"file 'file:{escaped}'", f"duration {end_us - previous_us}us"])
            previous_us = end_us
            if shot.channels:
                pan = ["-af", "pan=stereo|c0=c0|c1=c0"] if shot.channels < channels else []
                _run([*FFMPEG, *LOCAL, "-i", str(path), "-map", "0:a:0", *pan,
                      "-f", "f32le", "-"], stdout=track)
            # Truncate codec padding or extend silence to the exact next sample.
            if channels:
                end = _samples(position, fps) * channels * 4
                track.truncate(end)
                track.seek(end)
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    inputs = [*LOCAL, "-f", "concat", "-safe", "0", "-i", str(manifest)]
    audio = []
    if channels:
        inputs.extend([*LOCAL, "-f", "f32le", "-ar", str(RATE), "-ac", str(channels), "-i", str(pcm)])
        audio = ["-map", "1:a:0", "-c:a", "aac", "-b:a", "192k"]
    # Short cutaways and clips with B-frames can have different decoder delays.
    # Keep their presentation timestamps and give packets one monotonic decode clock.
    delay = max(shot.decode_delay for shot in specs.values())
    step = f"round(1/({fps}*TB))"
    clock = f"setts=pts=PTS:dts=(N-{delay})*{step}:duration={step}"
    # Preserve zero video PTS when the first shot includes an AAC priming packet.
    _run([*FFMPEG, "-copyts", *inputs, "-map", "0:v:0", "-c:v", "copy", "-bsf:v", clock, *audio,
          "-movie_timescale", timescale, "-movflags", "+faststart", str(movie)])


def assemble(movies: list[Path], target: Path, *, width=None, height=None, fps=None) -> dict:
    """Check project constraints and infer unspecified dimensions and fps from the first shot."""
    if not movies or target.suffix.lower() != ".mp4":
        raise ValueError("Supply at least one shot and a new .mp4 destination.")
    if target.exists() or target.is_symlink():
        raise ValueError(f"Choose an unused film destination: {target}")
    paths = [p.resolve(strict=True) for p in movies]
    if any(not p.is_file() or p.suffix.lower() != ".mp4" or "\n" in str(p) or "\r" in str(p)
           for p in paths):
        raise ValueError("Each shot must be a local MP4 file.")
    specs = {p: _inspect(p) for p in dict.fromkeys(paths)}
    first = specs[paths[0]]
    for name, value in (("width", width), ("height", height), ("fps", fps)):
        if value is not None and type(value) is not int:
            raise ValueError(f"Project {name} must be an integer.")
    width = first.width if width is None else width
    height = first.height if height is None else height
    fps = first.fps if fps is None else fps
    for path, shot in specs.items():
        if shot.format != (width, height, fps):
            raise ValueError(f"Expected {width}x{height} at {fps} fps, got "
                             f"{shot.width}x{shot.height} at {shot.fps} fps in {path}")
    source = {p: _pictures(p, shot) for p, shot in specs.items()}
    expected = [checksum for p in paths for checksum in source[p]]
    channels = max(shot.channels for shot in specs.values())
    audio_samples = _samples(len(expected), fps) if channels else 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".film-") as temp:
        movie = Path(temp).resolve() / "movie.mp4"
        if (len(paths) == 1 and first.audio_samples == audio_samples
                and first.duration == Fraction(first.frames, fps)):
            shutil.copyfile(paths[0], movie)
        else:
            _join(paths, specs, channels, movie)
        result = _inspect(movie)
        if (result.format != first.format or result.channels != channels
                or result.duration != Fraction(result.frames, fps)
                or result.audio_samples != audio_samples or _pictures(movie, result) != expected):
            raise ValueError("The assembled film changed a picture, cut, format or audio track.")
        if len(specs)>1:
            _check_colors(paths,specs,movie,result)
        with movie.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if os.name == "nt":
            os.rename(movie, target)
        else:
            os.link(movie, target)
    return {"frames": result.frames, "fps": fps, "width": width, "height": height,
            "duration_s": result.frames / fps, "audio": bool(channels), "output_sha256": digest,
            "video_encoding": "copy", "shot_frames": [specs[p].frames for p in paths],
            "verification": {"decoded_frames": result.frames, "framecrc_match": True,
                             "continuous_pts": True, "audio_channels": channels,
                             "audio_samples": result.audio_samples}}
