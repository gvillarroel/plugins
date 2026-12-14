# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26,<3"]
# ///
"""Join verified explain projects into an MP4 with chapters and optional Spanish subtitles."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import wave

from architecture import EXAMPLES, digest, load, require, write
from architecture_series import episode_id, series_entries, verified
from caption_tracks import parse_srt
from film_assembly import assemble

RATE = 48000
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file"]


def stamp(ms):
    seconds, ms = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def shift(rows, offset, fps, first):
    """Round once per episode on the shared frame clock."""
    origin = round(Fraction(offset * 1000, fps))
    for number, row in enumerate(rows, first):
        a = stamp(origin + row["startMs"])
        b = stamp(origin + row["endMs"])
        yield f"{number}\n{a} --> {b}\n{row['text']}\n\n"


def escape(text):
    return "".join("\\" + c if c in "\\;#=" else c for c in text)


def append_audio(target, project, start, frames, fps):
    # Avoid cumulative AAC encoder delay. Use the original validated PCM masters.
    size = frames * RATE // fps
    with wave.open(str(project / "audio/master.wav"), "rb") as src:
        require((src.getnchannels(), src.getframerate(), src.getsampwidth()) == (1, RATE, 2),
                "The source must be a 48 kHz 16-bit mono master.")
        pad = size - src.getnframes()
        require(0 <= pad < RATE / fps, "Master duration differs from the picture clock.")
        while block := src.readframes(RATE):
            target.writeframesraw(block)
    target.writeframesraw(b"\0\0" * pad)
    require(target.tell() == (start + frames) * RATE // fps, "Audio alignment error.")
    events = []
    for scene in load(project / "audio/timeline.json")["scenes"]:
        for effect in scene.get("effects", []):
            at = effect["absolute_start_sample"] + start * RATE // fps
            events.append(dict(effect, absolute_start_sample=at))
    return {"end_sample": target.tell(), "effects": events}


def frame_hashes(path):
    """Check the final mux against the verified video-only assembly."""
    proof = subprocess.check_output([*FFMPEG, "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
                                     "-threads", "1", "-f", "framemd5", "-"])
    return [row for row in proof.splitlines() if row and not row.startswith(b"#")]


def build(base, contents, output):
    from check_narrated_export import verify

    base, output = base.resolve(), output.resolve()
    require(output.suffix.lower() == ".mp4", "Use an MP4 output path.")
    entries = series_entries(base, contents, output, episode_id)
    srt, report = output.with_suffix(".srt"), output.with_suffix(".review.json")
    require(not any(p.exists() or p.is_symlink() for p in (output, srt, report)),
            "Choose a new destination so the previous MP4, SRT and review remain intact.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".series-", dir=output.parent) as temp:
        work = Path(temp)
        master, sub, metadata = work/"master.wav", work/"captions.srt", work/"chapters.txt"
        frames, shots, chapters, blocks, originals = 0, [], [], [], {}
        tags = [";FFMETADATA1", "title=" + escape(contents["title"])]
        fps = None
        with wave.open(str(master), "wb") as audio:
            audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            for index, entry in enumerate(entries):
                key = episode_id(entry)
                project, story, timeline, _, fingerprint = verified(base, key)
                fps = fps or timeline["fps"]
                require(fps == timeline["fps"] and RATE % fps == 0, "All episodes must use the same frame rate.")
                originals[key] = fingerprint
                shot = work / f"episode-{index}.mp4"
                subprocess.run([*FFMPEG, "-i", str(project/"video.mp4"), "-map", "0:v:0", "-c:v", "copy",
                                "-map_chapters", "-1", "-map_metadata", "-1", "-movie_timescale", str(RATE),
                                str(shot)], check=True)
                shots.append(shot)
                rows = parse_srt((project/"audio/captions.srt").read_text(encoding="utf-8-sig"))
                blocks.extend(shift(rows, frames, fps, len(blocks)+1))
                end = frames + timeline["frames"]
                title = story["title"]
                voice = append_audio(audio, project, frames, timeline["frames"], fps)
                chapters.append(dict(id=key, start=frames, end=end, title=title, voice=voice))
                tags.extend(["[CHAPTER]", f"TIMEBASE=1/{fps}", f"START={frames}", f"END={end}", "title="+escape(title)])
                frames = end
        sub.write_text("".join(blocks), encoding="utf-8")
        metadata.write_text("\n".join(tags) + "\n", encoding="utf-8")
        track, movie = work/"frames.mp4", work/"film.mp4"
        edit = assemble(shots, track, fps=fps)
        require(edit["shot_frames"] == [c["end"] - c["start"] for c in chapters], "Wrong chapter lengths.")
        subprocess.run([*FFMPEG, "-i", str(track), "-i", str(master), "-i", str(sub), "-f", "ffmetadata",
                        "-i", str(metadata), "-map", "0:v:0", "-map", "1:a:0", "-map", "2:s:0", "-map_chapters", "3",
                        "-map_metadata", "3", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-c:s", "mov_text",
                        "-metadata:s:s:0", "language=spa", "-metadata:s:a:0", "language=spa", "-disposition:s:0", "0",
                        "-movie_timescale", str(RATE), "-movflags", "+faststart", str(movie)], check=True)
        review = verify(movie, master, sub, chapters, fps, "spa", RATE)
        require(review["ok"], "Final audio, subtitle or chapter verification failed. " + str(review)[:800])
        hashes = frame_hashes(movie)
        require(len(hashes) == frames and hashes == frame_hashes(track), "Picture or timing mismatch after muxing.")
        result = {"sha256": digest(movie), "fps": fps, "frames": frames, "duration_s": round(frames / fps, 3),
                  "episodes": len(entries), "captions": len(blocks), "ok": True}
        proof = work / "review.json"
        write(proof, dict(result, originals=originals, assembly=edit, audioAndCaptions=review, finalFrameMd5Match=True,
                          chapters=[{k: v for k, v in c.items() if k != "voice"} for c in chapters]))
        sub.replace(srt)
        proof.replace(report)
        movie.replace(output)
        return dict(result, movie=str(output), subtitles=str(srt), review=str(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", required=True, type=Path)
    parser.add_argument("--series", type=Path, default=EXAMPLES / "serie.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.projects, load(args.series), args.output)))
    except (OSError, KeyError, TypeError, ValueError, wave.Error, subprocess.CalledProcessError) as error:
        parser.exit(2, f"Series: {error}\n")
