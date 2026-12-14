"""Turn an editable architecture story into a measured Line World production."""
from __future__ import annotations

from hashlib import sha256
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit

from narration_review import inspect as inspect_script


HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
ART = SKILL / "assets/architecture"
EXAMPLES = SKILL / "assets/examples/architecture"
VOICE = SKILL.parent / "media-use/audio/scripts/scene_audio.py"
PALETTES = SKILL / "assets/palettes/video-colors.json"
EXAMPLE_IDS = ("requisitos", "componentes", "reintentos", "eventos", "rendimiento", "capacidad", "frontera", "canales")
ICONS = {"seat", "ticket", "person", "glasses", "phone", "server", "database",
         "clock", "key", "envelope", "tray", "document", "browser", "cloud", "queue", "box", "printer", "calendar"}
ROLES = {"client": "secondary", "service": "special", "store": "primary", "delivery": "positive", "rule": "tertiary"}
SOUNDS = {"tap", "sent", "done", "lock", "fault", "punch"}
# Layout: nodes, minimum and maximum number of spoken actions.
LAYOUTS = {"spotlight": (1, 1, 1), "race": (3, 1, 4), "flow": (3, 1, 6),
           "sequence": (2, 1, 4), "proof": (1, 2, 4), "bundle": (3, 3, 3), "budget": (0, 3, 3),
           "queue": (3, 1, 12), "threshold": (1, 1, 12), "boundary": (5, 1, 10)}
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
FONTS = ("open-sans-latin-wght-normal.woff2", "OFL.txt")


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    value = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as f:
        f.write(value)
    Path(f.name).replace(path)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_fields(row, allowed, context):
    extra = set(row) - set(allowed)
    require(not extra, f"{context}: unsupported fields {sorted(extra)}.")


def valid_reference(url):
    if not isinstance(url, str) or not url.isprintable() or re.search(r"\s|\\", url):
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme == "https" and bool(parts.hostname) and parts.username is None
                and (parts.port is None or parts.port > 0))
    except ValueError:
        return False


def words(record, key, context, limit=2000):
    text = record.get(key)
    require(isinstance(text, str) and text.strip() == text and 0 < len(text) <= limit and text.isprintable(),
            f"{context}.{key}: use one nonempty line up to {limit} characters.")
    return text


def validate_step(step, view, where):
    require(isinstance(step, dict), f"{where}: expected a spoken action.")
    say = words(step, "say", where, 215)
    require(say[-1] in ".?!" and not re.search(r"(?<=[.!?])\s+", say),
            f"{where}.say: provide exactly one sentence ending in . ? or !")
    if "sound" in step:
        require(words(step, "sound", where) in SOUNDS, f"{where}.sound: choose one of {sorted(SOUNDS)}.")
    fields = {"say", "sound"}
    if "soundAt" in step:
        t = step["soundAt"]
        require("sound" in step and type(t) in (int, float) and 0 <= t < 1,
                f"{where}.soundAt: give a sound and a fraction in [0, 1).")
        fields.add("soundAt")
    if view == "queue":
        fields.update(("arrivals", "capacity"))
        for field in ("arrivals", "capacity"):
            require(type(step.get(field)) is int and 0 <= step[field] <= 10,
                    f"{where}.{field}: use an integer from 0 to 10.")
    if view == "race":
        fields.update(("left", "right", "action"))
        words(step, "left", where, 24)
        words(step, "right", where, 24)
        require(step.get("action") in ("in", "out", "hold", "conflict", "result"),
                f"{where}.action: in, out, hold, conflict or result.")
        if step["action"] == "result":
            fields.add("winner")
            require(step.get("winner") in ("left", "right"), f"{where}.winner: select left or right.")
    if view in ("flow", "sequence", "proof", "bundle", "budget", "threshold", "boundary"):
        fields.add("label")
        words(step, "label", where, 36)
    if view in ("spotlight", "flow", "proof", "boundary"):
        fields.add("value")
        words(step, "value", where, 38)
    if view == "proof" and "code" in step:
        fields.add("code")
        words(step, "code", where, 6)
    if view == "threshold":
        fields.update(("at", "expect"))
        require(type(step.get("at")) is int, f"{where}.at: use a whole number.")
    if view in ("flow", "boundary"):
        fields.update(("edge", "reverse", "lost"))
        last = 1 if view == "flow" else 3
        require(type(step.get("edge")) is int and 0 <= step["edge"] <= last, f"{where}.edge: select 0 to {last}.")
    if view == "sequence":
        fields.update(("direction", "lost", "pause", "receipt"))
        require(step.get("direction") in ("left", "right"), f"{where}.direction: left or right.")
        require(sum(bool(step.get(k)) for k in ("pause", "lost", "receipt")) <= 1,
                f"{where}: choose just one of pause, lost or receipt.")
    for key in ("reverse", "lost", "pause", "receipt"):
        require(type(step.get(key, False)) is bool, f"{where}.{key}: expected a boolean.")
    check_fields(step, fields, where)


def threshold_results(scale, steps):
    """Check the contract before the animation can label a boundary test as passing."""
    require(isinstance(scale, dict), "A threshold needs a scale.")
    check_fields(scale, ("from", "to", "limit", "op", "metric", "pass", "fail"), "scale")
    for n in ("metric", "pass", "fail"):
        words(scale, n, "scale", 30)
    require(scale["pass"] != scale["fail"], "Use distinct results for the two sides of a limit.")
    require(all(type(scale.get(n)) is int for n in ("from", "to", "limit")), "Use whole numbers on the scale.")
    a, b, limit = scale["from"], scale["to"], scale["limit"]
    require(-999 <= a <= limit <= b <= 999 and 1 <= b-a <= 12, "Show 2–13 values including the limit, within ±999.")
    op = scale.get("op")
    require(op in ("<", "<=", ">", ">="), "Use a strict or inclusive inequality in scale.op.")
    results = []
    for step in steps:
        v = step["at"]
        require(a <= v <= b, "The observation falls outside the displayed scale.")
        valid = {"<": v < limit, "<=": v <= limit, ">": v > limit, ">=": v >= limit}[op]
        if "expect" in step:
            require(step["expect"] is valid, f"The expected outcome does not match {v} {op} {limit}.")
        results.append(valid)
    return results


def counts(sample):
    """Use integer arithmetic at the threshold, including partial percentages."""
    require(isinstance(sample, dict), "budget needs a sample.")
    check_fields(sample, ("label", "total", "slow", "errors", "target"), "sample")
    words(sample, "label", "sample", 30)
    for key in ("total", "slow", "errors", "target"):
        require(type(sample.get(key)) is int, f"sample.{key} must be an integer.")
    n = sample["total"]
    require(1 <= n <= 200 and min(sample["slow"], sample["errors"]) >= 0 and
            sample["slow"] + sample["errors"] <= n and 1 <= sample["target"] <= 100,
            "Use 1–200 observations, disjoint slow and failed counts and a target in 1–100.")
    good = n - sample["slow"] - sample["errors"]
    minimum = (n * sample["target"] + 99) // 100
    return {"good": good, "minimum": minimum, "met": good >= minimum}


def queues(scenes):
    """Each job has one position in FIFO order. Arrivals precede completion."""
    batches = {}
    previous = None
    for scene in scenes:
        if scene["view"] != "queue":
            previous = None
            continue
        key = scene["id"]
        if scene.get("continue"):
            require(previous == scene["nodes"] and "initial" not in scene,
                    f"{key}: continue needs the same three actors in the preceding queue.")
        else:
            backlog, minute, finished = scene.get("initial", 0), 0, 0
            require(type(backlog) is int and 0 <= backlog <= 10, f"{key}: invalid initial queue.")
        previous = scene["nodes"]
        batches[key] = []
        for step in scene["steps"]:
            minute += 1
            available = backlog + step["arrivals"]
            require(available <= 10, f"{key}: minute {minute} exceeds the ten visible jobs. Split into equal batches.")
            processed = min(available, step["capacity"])
            batches[key].append({"minute": minute, "waiting": backlog, "firstJob": finished+1, "processed": processed,
                                  "remaining": available-processed})
            backlog = available-processed
            finished += processed
    return batches


def validate(story):
    require(isinstance(story, dict), "The story must be a JSON object.")
    check_fields(story, ("title", "question", "source", "references", "palette", "preset", "voice", "fps", "width",
                         "height", "pronunciations", "actors", "scenes"), "story")
    for name in ("title", "question", "source"):
        words(story, name, "story")
    references = story.get("references", [])
    require(isinstance(references, list) and all(map(valid_reference, references)),
            "Use an array of direct HTTPS references.")
    pronunciations = story.get("pronunciations", {})
    require(isinstance(pronunciations, dict) and all(isinstance(v, str) and v.strip() and v.isprintable()
            for pair in pronunciations.items() for v in pair), "Map each spelling to a spoken pronunciation.")
    require(story.get("palette", "auto") in ("auto", "colorset1", "colorset2"), "Unknown palette.")
    require(story.get("preset", "neutral") in ("neutral", "deliberate", "brisk"), "Unknown voice preset.")
    require(story.get("voice", "es_MX-claude-high") in ("es_MX-claude-high", "es_AR-daniela-high"), "Unknown voice.")
    require(type(story.get("fps", 30)) is int and story.get("fps", 30) in (24, 25, 30, 50, 60), "Unsupported fps.")
    require(type(story.get("width", 1920)) is int and type(story.get("height", 1080)) is int and
            [story.get("width", 1920), story.get("height", 1080)] in ([1920, 1080], [1280, 720]),
            "Use 1920×1080 or 1280×720 for these layouts.")
    actors = story.get("actors")
    require(isinstance(actors, dict), "Provide an actors object.")
    for name, actor in actors.items():
        require(isinstance(name, str) and SLUG.fullmatch(name) and isinstance(actor, dict), f"Invalid actor {name!r}.")
        check_fields(actor, ("icon", "label", "code", "role"), name)
        require(words(actor, "icon", name) in ICONS, f"{name}.icon: choose from {sorted(ICONS)}.")
        words(actor, "label", name, 28)
        if "code" in actor:
            words(actor, "code", name, 6)
        if "role" in actor:
            require(words(actor, "role", name) in ROLES, f"{name}.role: choose from {sorted(ROLES)}.")
    scenes = story.get("scenes")
    require(isinstance(scenes, list) and scenes, "Provide at least one scene.")
    known = set()
    for scene in scenes:
        require(isinstance(scene, dict), "Expected a scene object.")
        key = words(scene, "id", "scene", 64)
        require(SLUG.fullmatch(key) and key not in known, f"{key}: expected a unique lowercase ID.")
        known.add(key)
        words(scene, "title", key, 100)
        view = words(scene, "view", key)
        require(view in LAYOUTS, f"{key}.view: choose from {sorted(LAYOUTS)}.")
        allowed = {"id", "view", "title", "nodes", "steps", "recording", "marks"}
        if view == "queue":
            allowed.update(("continue", "initial"))
            require(type(scene.get("continue", False)) is bool, f"{key}.continue must be true or false.")
        if view == "budget":
            allowed.add("sample")
        if view == "threshold":
            allowed.add("scale")
        if view == "boundary":
            allowed.add("scope")
            words(scene, "scope", key, 32)
        check_fields(scene, allowed, key)
        count, low, high = LAYOUTS[view]
        nodes = scene.get("nodes", [])
        require(isinstance(nodes, list) and len(nodes) == count and all(isinstance(n, str) and n in actors for n in nodes)
                and len(set(nodes)) == count, f"{key}: {view} needs {count} distinct known actors in nodes.")
        steps = scene.get("steps")
        require(isinstance(steps, list) and low <= len(steps) <= high, f"{key} needs {low}–{high} steps.")
        for i, step in enumerate(steps):
            validate_step(step, view, f"{key}.steps[{i}]")
        if view == "threshold":
            threshold_results(scene.get("scale"), steps)
        if view == "proof" and any("code" in step for step in steps):
            require(actors[nodes[0]]["icon"] in ("seat", "ticket", "phone", "database", "key", "document", "calendar"),
                    f"{key}: this illustration does not display a code.")
        if view == "budget":
            expected = "Cumple" if counts(scene.get("sample"))["met"] else "No cumple"
            require(steps[-1]["label"] == expected,
                    f"{key}: the sample implies '{expected}' as the final label. Check your claim.")
        if "recording" in scene:
            filename = words(scene, "recording", key, 160)
            require(re.fullmatch(r"[\w-]+\.(?:wav|flac|mp3)", filename), f"{key}: use a local recording filename.")
            require(isinstance(scene.get("marks"), list) and len(scene["marks"]) == len(steps),
                    f"{key}: one pair of measured times per recorded phrase is required.")
            last = 0
            for pair in scene["marks"]:
                require(isinstance(pair, list) and len(pair) == 2 and
                        all(type(x) in (int, float) and math.isfinite(x) for x in pair) and last <= pair[0] < pair[1],
                        f"{key}: use ordered, nonoverlapping start/end seconds.")
                last = pair[1]
        elif "marks" in scene:
            raise ValueError(f"{key}: measured marks require a local recording.")
    queues(scenes)
    return story


def palette_decision(story):
    explicit = story.get("palette", "auto")
    roles = {k: a["role"] for k, a in story["actors"].items() if "role" in a}
    peak = max(len({roles[k] for k in scene.get("nodes", []) if k in roles}) for scene in story["scenes"])
    palette = ("colorset2" if peak >= 3 else "colorset1") if explicit == "auto" else explicit
    colors = load(PALETTES)["colorsets"][palette]
    reason = ("Explicit choice" if explicit != "auto" else
              "At least three simultaneous component roles" if peak >= 3 else "Direct labels and distinct silhouettes")
    return {"selected": palette, "reason": reason, "maxRoles": peak,
            "actors": {k: colors["roles"][ROLES[v]] for k, v in roles.items()} if palette == "colorset2" else {},
            "guide": colors["roles"]["primary"]}


def catalog():
    """Offer editable examples by their question. Listing never creates a project or loads a voice."""
    rows = []
    for key in EXAMPLE_IDS:
        path = EXAMPLES / (key + ".json")
        story = validate(load(path))
        rows.append({"id": key, "title": story["title"], "question": story["question"], "source": str(path),
                     "views": list(dict.fromkeys(c["view"] for c in story["scenes"])),
                     "palette": palette_decision(story)["selected"]})
    return rows


def narration(story):
    """One visible action per phrase. Audio boundaries come from the voice producer."""
    recipe = {"voice": story.get("voice", "es_MX-claude-high"), "preset": story.get("preset", "neutral"),
              "caption_layout": "es-lectura", "pronunciations": story.get("pronunciations", {}), "scenes": []}
    for scene in story["scenes"]:
        steps = scene["steps"]
        line = {"id": scene["id"], "text": " ".join(step["say"] for step in steps),
                "lead_s": .19, "tail_s": .92 if scene is story["scenes"][-1] else .34}
        if "recording" in scene:
            line["file"] = scene["recording"]
            line["marks"] = [{"text": step["say"], "start_s": pair[0], "end_s": pair[1]}
                             for step, pair in zip(steps, scene["marks"])]
        line["effects"] = []
        for j, step in enumerate(steps):
            if sound := step.get("sound"):
                effect = {"file": f"sounds/{sound}.wav", "at_sentence": j+1,
                          "peak_dbfs": -26 if sound in {"fault", "done"} else -24}
                if "soundAt" in step:
                    effect["beat_progress"] = step["soundAt"]
                line["effects"].append(effect)
        recipe["scenes"].append(line)
    return recipe


def run(*args):
    process = subprocess.run(list(map(str, args)), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if process.returncode:
        detail = (process.stdout + process.stderr).decode("utf-8", "replace").strip()
        raise ValueError(f"{Path(args[0]).name} failed. {detail[-2200:]}")


def generate_voice(project, recipe):
    inputs = [VOICE, VOICE.with_name("spanish_captions.py")]
    for scene in recipe["scenes"]:
        if "file" in scene:
            inputs.append(project / scene["file"])
        for effect in scene["effects"]:
            target = project / effect["file"]
            target.parent.mkdir(exist_ok=True)
            if not target.exists():
                shutil.copyfile(ART / effect["file"], target)
            inputs.append(target)
    write(project / "narration.json", recipe)
    write(project / "script-review.json", inspect_script(recipe))
    signature = [digest(p) for p in [project / "narration.json", *inputs]]
    cache = project / "audio-cache.json"
    audio = project / "audio"
    files = [audio / key for key in ("master.wav", "timeline.json", "captions.srt")]
    cached = cache.exists() and all(f.is_file() for f in files) and load(cache) == {
        "inputs": signature, "outputs": list(map(digest, files))}
    if not cached:
        run("uv", "run", "--python", "3.13", "--script", VOICE, project / "narration.json", "--out", audio)
        write(cache, {"inputs": signature, "outputs": list(map(digest, files))})
    return load(audio / "timeline.json"), cached


# Horizontally exclusive regions follow the camera cuts. A row in a sequence
# has one travelling message and two stationary endpoints. A proof animates
# both the subject's progress arc and the current evidence mark.
REGIONS = {
    "spotlight": (("audience-left", "subject", "audience-right"), (.355, .645)),
    "race": (("left", "resource", "right"), (1/3, 2/3)),
    "flow": (("first", "middle", "last"), (1/3, 2/3)),
    "sequence": (("sender-line", "message", "receiver-line"), (.26, .74)),
    "proof": (("subject", "evidence"), (.395,)),
    "bundle": (("records", "commit", "storage"), (.364, .711)),
    "budget": (("observations", "result"), (.515,)),
    "queue": (("incoming", "backlog", "completed"), (.24, .76)),
    "threshold": (("lower", "middle", "upper"), (1/3, 2/3)),
    "boundary": (("channels", "coordinator", "dependencies"), (.36, .65)),
}


def focus_region(view, index, step):
    if view == "boundary":
        towards_hub = (step["edge"] < 2) != step.get("reverse", False)
        return 1 if towards_hub else 0 if step["edge"] < 2 else 2
    if view == "flow":
        return step["edge"] + (0 if step.get("reverse") else 1)
    if view in ("budget", "bundle"):
        return min(index, len(REGIONS[view][0]) - 1)
    return 1


def direct(story, audio):
    """Use one rounded clock across cuts, caption coverage, browser and encoder."""
    fps = story.get("fps", 30)
    rate = audio["sample_rate"]
    total = math.ceil(audio["master"]["samples"] * fps / rate)
    score = dict(fps=fps, frames=total, tracks={}, beats=[])
    stages = []
    batches = queues(story["scenes"])
    decision = palette_decision(story)
    colors = load(PALETTES)["colorsets"][decision["selected"]]
    for scene, recording in zip(story["scenes"], audio["scenes"], strict=True):
        key, view = scene["id"], scene["view"]
        phrases = recording["sentences"]
        require(recording["id"] == key and len(phrases) == len(scene["steps"]), f"{key}: voice and actions differ.")
        start = round(recording["start_sample"] * fps / rate)
        end = round(recording["end_sample"] * fps / rate) if recording is not audio["scenes"][-1] else total
        stage = dict(scene, start=start, end=end, steps=[])
        if view == "budget":
            stage["sample"] = {**scene["sample"], **counts(scene["sample"])}
        if view == "threshold":
            cases = threshold_results(scene["scale"], scene["steps"])
        names, splits = REGIONS[view]
        available = [f"{key}.{name}" for name in names]
        for name, x0, x1 in zip(available, (0, *splits), (*splits, 1), strict=True):
            score["tracks"][name] = {"box": [x0, 0, x1-x0, 1]}
        starts = [start, *(round(p["absolute_start_sample"] * fps / rate) for p in phrases[1:]), end]
        for i, (step, phrase) in enumerate(zip(scene["steps"], phrases)):
            a, b = starts[i:i+2]
            require(b-a >= fps, f"{key}.{i}: leave at least one second to read this step.")
            require(phrase["text"] == step["say"], f"{key}.{i}: the voice transcript changed.")
            stage["steps"].append(dict(step, start=a, end=b, speechStart=phrase["absolute_start_sample"] / rate,
                                       speechEnd=phrase["absolute_end_sample"] / rate))
            if view == "queue":
                stage["steps"][-1].update(batches[key][i])
            if view == "threshold":
                stage["steps"][-1]["accepted"] = cases[i]
                span = scene["scale"]["to"] - scene["scale"]["from"]
                x = 218 + 1484 * (step["at"] - scene["scale"]["from"]) / span
                focus = available[int(x // 640)]
            else:
                focus = available[focus_region(view, i, step)]
            # Long reading holds can contain a single transfer or a settled
            # endpoint. Only proof scenes promise two continuous movements.
            dynamic = view == "proof"
            score["beats"].append(dict(start=a, end=b, focus=focus, visible=available, moving=available,
                                       mode="motion" if dynamic else "read", idea=step["say"], cut=i == 0))
        stages.append(stage)
    # Include any adjacent phrase straddling a frame boundary, even on a cut.
    spoken = [(s["id"], j, math.floor(p["absolute_start_sample"]*fps/rate),
               math.ceil(p["absolute_end_sample"]*fps/rate))
              for s in audio["scenes"] for j, p in enumerate(s["sentences"])]
    for beat in score["beats"]:
        beat["cues"] = [{"scene": sid, "sentence": j} for sid, j, a, b in spoken if a < beat["end"] and b > beat["start"]]
    content = dict(story=dict(story, width=story.get("width", 1920), height=story.get("height", 1080)),
                   scenes=stages, frames=total, fps=fps, decision=decision, palette=colors)
    return content, score


def build_stage(project, content, score):
    assets = ["timeline.js", "scenes.js", "drawing.js", *FONTS]
    for name in [*assets[1:], "stage.html"]:
        shutil.copyfile(ART / name, project / name)
    # Offline preview and the clean export use the same JS and measured master.
    preview = (ART / "stage.html").read_text(encoding="utf-8").replace(
        'if (!location.search.includes("preview")) return;', '')
    (project / "index.html").write_text(preview, encoding="utf-8")
    source = json.dumps(content, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    (project / "timeline.js").write_text("window.production=" + source + ";\n", encoding="utf-8")
    write(project / "attention.json", score)
    write(project / "timing.json", {k: content[k] for k in ("fps", "frames", "decision", "scenes")})
    spec = {"width": content["story"]["width"], "height": content["story"]["height"], "fps": score["fps"],
            "audioTimeline": "audio/timeline.json", "attention": "attention.json", "assets": assets,
            "captionMode": "verbatim", "language": "spa", "scenes": [
                dict(id=s["id"], title=s["title"], html="stage.html") for s in content["scenes"]]}
    write(project / "narrated.json", spec)


def explain(project, source=None, example=None, *, plan_only=False, preview=False, draft=False):
    require(not (source and example), "Choose a JSON story or --example, not both.")
    if example:
        require(example in EXAMPLE_IDS, "Choose an architecture example: " + ", ".join(EXAMPLE_IDS))
        source = EXAMPLES / (example + ".json")
    if project:
        project = Path(project).resolve()
        require(not project.is_relative_to(SKILL.parent.parent), "Keep projects outside the plugin.")
    require(project or source, "Supply a JSON story, --example or a project with story.json.")
    local = project / "story.json" if project else None
    source = Path(source).resolve() if source else local
    story = validate(load(source))
    result = dict(delivery="plan", title=story["title"], paletteDecision=palette_decision(story),
                  scenes=len(story["scenes"]), phrases=sum(len(s["steps"]) for s in story["scenes"]),
                  width=story.get("width", 1920), height=story.get("height", 1080), fps=story.get("fps", 30))
    if plan_only:
        return result
    require(project is not None, "Rendering needs --project.")
    project.mkdir(exist_ok=True, parents=True)
    marker = project / ".line-world-explain"
    if not marker.exists():
        reserved = {"narrated.json", "timeline.js", "attention.json", "index.html", "stage.html", "video.mp4",
                    "scenes.js", "drawing.js", "timing.json", "audio", "narration.json", "audio-cache.json",
                    "geometry.json", "preflight.json", "review.json", "script-review.json", *FONTS}
        require(not any((project / n).exists() for n in reserved), "Choose a new project folder to protect existing work.")
    else:
        require(marker.read_text(encoding="ascii").strip() == "architecture-v1", "Invalid architecture project marker.")
    if local.exists():
        require(load(local) == story, "This project has local changes. Edit story.json and run explain --project FOLDER.")
    else:
        shutil.copyfile(source, local)
    for scene in story["scenes"]:
        if file := scene.get("recording"):
            if not (project / file).exists():
                shutil.copyfile(source.parent / file, project / file)
    marker.write_text("architecture-v1\n", encoding="ascii")
    if draft:
        return dict(result, delivery="draft", story=str(local))
    timeline, cached = generate_voice(project, narration(story))
    content, score = direct(story, timeline)
    build_stage(project, content, score)
    audit_path = project / "geometry.json"
    run("uv", "run", "--script", HERE / "architecture_check.py", project, "--report", audit_path)
    result.update(delivery="preview", preview=str(project / "index.html"), story=str(local), audioReused=cached,
                  duration_s=score["frames"] / score["fps"], frames=score["frames"], audit=str(audit_path))
    composer = ["uv", "run", "--script", HERE / "compose_narrated.py", project / "narrated.json"]
    run(*composer, "--preflight", "--report", project / "preflight.json")
    if preview:
        return result
    movie, receipt = project / "video.mp4", project / "review.json"
    run(*composer, "--output", movie, "--report", receipt)
    require(load(receipt).get("published") and movie.is_file(), "No verified MP4 was published.")
    result.update(delivery="rendered", movie=str(movie), receipt=str(receipt), output_sha256=digest(movie))
    return result
