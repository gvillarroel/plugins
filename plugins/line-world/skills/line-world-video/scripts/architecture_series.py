"""Package verified explain projects as an offline player with chapter quizzes."""
import argparse
import base64
import json
from pathlib import Path
import subprocess

from architecture import ART, EXAMPLES, EXAMPLE_IDS, FONTS, SLUG, digest, explain, load, require, validate, words
from caption_tracks import compare_authored_srt, extract, webvtt, write_atomic


def b64(data):
    return base64.b64encode(data).decode("ascii")


def script_data(value):
    # Never interpolate user-supplied text into markup or script source.
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def episode_id(entry):
    require(isinstance(entry, dict), "Each episode needs a JSON object.")
    key = words(entry, "id", "episode")
    require(SLUG.fullmatch(key), "Use a project folder name as the episode ID.")
    return key


def validate_entry(entry):
    key = episode_id(entry)
    for name in ("topic", "poster", "review", "quiz", "why"):
        words(entry, name, key)
    if "referenceLabel" in entry:
        words(entry, "referenceLabel", key)
    options = entry.get("options")
    require(isinstance(options, list) and 2 <= len(options) <= 5 and
            all(isinstance(o, str) and o.strip() for o in options) and len(set(options)) == len(options),
            f"{key}: give two to five different answers.")
    require(type(entry.get("answer")) is int and 0 <= entry["answer"] < len(options),
            f"{key}: choose a valid zero-based answer.")
    return key


def verified(base, key):
    """Reuse the checked project after copying it to a new location, without trusting absolute paths."""
    project = (base / key).resolve()
    require(project.parent == base, f"Invalid project directory for {key}.")
    movie = project / "video.mp4"
    story = validate(load(project / "story.json"))
    review = load(project / "review.json")
    require(review.get("ok") and review.get("published") and review.get("candidateSha256") == digest(movie),
            f"{key}: render a verified video.mp4 first.")
    data = (project / "timeline.js").read_text(encoding="utf-8")
    content = json.loads(data.removeprefix("window.production=").strip().removesuffix(";"))
    normalized = dict(story, width=story.get("width", 1920), height=story.get("height", 1080))
    require(normalized == content["story"], f"{key}: rebuild after changing the story.")
    original = {Path(filename.replace("\\", "/")).name: fingerprint for filename, fingerprint in review["inputs"].items()}
    for name in ("timeline.js", "audio/master.wav", "audio/timeline.json", "audio/captions.srt", "attention.json",
                 "narrated.json", "scenes.js", "drawing.js", "stage.html", *FONTS):
        path = project / name
        require(digest(path) == original.get(path.name), f"{key}: stale render for {path.name}.")
    captions = extract(movie, "spa")["cues"]
    srt = project / "audio/captions.srt"
    require(compare_authored_srt(captions, srt)["ok"], f"{key}: captions differ from the film.")
    return project, story, content, captions, review["candidateSha256"]


def episode(base, entry):
    key = validate_entry(entry)
    project, story, content, captions, fingerprint = verified(base, key)
    movie = project / "video.mp4"
    srt = project / "audio/captions.srt"
    fps = content["fps"]
    chapters = [dict(id=s["id"], title=s["title"], start=s["start"]/fps, end=s["end"]/fps) for s in content["scenes"]]
    sections = {s["id"]: s for s in chapters}
    require(entry["poster"] in sections and entry["review"] in sections, f"{key}: unknown chapter ID.")
    part = sections[entry["poster"]]
    at = part["start"] + .91*(part["end"]-part["start"])
    poster = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(movie), "-frames:v", "1",
                                      "-vf", "scale=1024:-2:flags=lanczos", "-c:v", "mjpeg", "-q:v", "2",
                                      "-f", "image2pipe", "-"])
    require(poster.startswith(b"\xff\xd8"), f"{key}: cannot decode the poster.")
    return dict(entry, story=story, chapters=chapters, duration=content["frames"]/fps,
                movie=b64(movie.read_bytes()), cover=b64(poster), vtt=webvtt(captions), cues=captions,
                captions=srt.read_text(encoding="utf-8-sig"), sha256=fingerprint)


def series_entries(base, contents, output, validator=validate_entry):
    require(isinstance(contents, dict), "Provide a series JSON object.")
    words(contents, "title", "series")
    entries = contents.get("episodes")
    require(isinstance(entries, list) and entries and len({validator(e) for e in entries}) == len(entries),
            "Use distinct project IDs.")
    require(all((base / e["id"]).resolve().parent == base for e in entries), "Keep each project in the series directory.")
    require(all(not output.is_relative_to((base / e["id"]).resolve()) for e in entries),
            "Save the series outside the individual projects.")
    return entries


def render_missing(base, entries):
    """Reuse existing productions. A modified or unverified MP4 requires an explicit re-render."""
    pending = []
    for entry in entries:
        key = entry["id"]
        project = base / key
        if (project / "video.mp4").exists():
            verified(base, key)
            continue
        if (project / "story.json").is_file():
            validate(load(project / "story.json"))
            pending.append((project, None))
        else:
            require(key in EXAMPLE_IDS, f"{key}: provide a story.json in the project first.")
            pending.append((project, key))
    for project, example in pending:
        explain(project, example=example)


def build(base, contents, output, *, render=False):
    base, output = base.resolve(), output.resolve()
    require(output.suffix.lower() == ".html", "Choose an HTML output file.")
    entries = series_entries(base, contents, output)
    if render:
        render_missing(base, entries)
    episodes = [episode(base, entry) for entry in entries]
    template = (ART / "series.html").read_text(encoding="utf-8")
    template = template.replace("@@FONT@@", b64((ART / FONTS[0]).read_bytes()))
    template = template.replace("@@OFL@@", (ART / FONTS[1]).read_text(encoding="utf-8"))
    value = dict(title=contents["title"], episodes=episodes)
    write_atomic(output, template.replace("@@SERIES@@", script_data(value)))
    return dict(player=str(output), sha256=digest(output), episodes=len(episodes),
                duration_s=round(sum(e["duration"] for e in episodes), 3))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--projects", required=True, type=Path, help="One subfolder per episode ID.")
    parser.add_argument("--series", type=Path, default=EXAMPLES / "serie.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--render-missing", action="store_true",
                        help="Render missing episodes from each local story.json or the matching built-in example.")
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.projects, load(args.series), args.output, render=args.render_missing)))
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"Series: {error}\n")
