"""Plan and render a short film from reusable, independently verified local shots."""
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile
from uuid import uuid4

from line_world import SKILL, from_brief, write_json
from narration_track import attach, check_recording, digest

REFERENCE = SKILL.parent / "reference-motion"
CHART = SKILL.parent / "line-world-d3"
KITS = SKILL / "assets/kits"
FORMAT_KEYS = {"width", "height", "fps"}
DEFAULT_KEYS = FORMAT_KEYS | {"locale", "sourceLocale"}
SEQUENCES = {"process": ("flujo", "carga", "mejora"), "rates": ("tasas", "conjunto")}

# Use the same data adapters as from-brief. Imported clips also need ffprobe.
sys.path[:0] = [str(REFERENCE / "scripts"), str(CHART / "scripts")]
from adapt_motion import adapt, output_format, read_records
from motion_recipe import compile_recipe, clock_frames, reveal_time, words
from video_chart import chart_html, check_data, frame_count, palette_decision

MOTION_SCRIPTS = ("motion.js", "diagram-motion.js", "systems-motion.js", "demo-art.js", "presets.js", "recipe.js")
PREVIEW_NAMES = {"clip":"Fragmento de video","still":"Imagen","ocean":"Mar de puntos","processor":"Procesador",
                 "conveyor":"Cinta transportadora","staged-network":"Diagrama","sequence":"Secuencia",
                 "fan-in":"Entradas","fan-out":"Distribución","hierarchy":"Jerarquía","exchange":"Mensajes",
                 "group-members":"Grupos","parallel-states":"Estados","data-chart":"Comparación",
                 "comparison":"Comparación","time-series":"Serie temporal","trend":"Evolución",
                 "time-series-reveal":"Serie temporal","rate-comparison":"Tasas","pooled-rate":"Tasa conjunta",
                 "paired-change":"Antes y después","trajectory-trace":"Trayectoria","interval-refinement":"Intervalos"}
PREVIEW_NAMES_EN = {
    "clip":"Video clip", "still":"Image", "ocean":"Dotted sea", "processor":"Processor",
    "conveyor":"Conveyor", "staged-network":"Diagram", "sequence":"Sequence", "fan-in":"Inputs",
    "fan-out":"Distribution", "hierarchy":"Hierarchy", "exchange":"Messages", "group-members":"Groups",
    "parallel-states":"States", "data-chart":"Comparison", "comparison":"Comparison",
    "time-series":"Time series", "trend":"Trend", "time-series-reveal":"Time series",
    "rate-comparison":"Rates", "pooled-rate":"Pooled rate", "paired-change":"Before and after",
    "trajectory-trace":"Trajectory", "interval-refinement":"Intervals",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def key(*parts):
    # Source column order matters, especially for tables. Never sort record keys.
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


def engine(chart):
    """Hash pixel and QA dependencies. The compiled recipe and direction are keyed separately."""
    scripts = SKILL / "scripts"
    files = [scripts / "line_world.py", scripts / "brief_film.py"]
    if chart:
        files.extend((CHART / "scripts").glob("video_chart*.*"))
        files.extend([CHART / "scripts/palette_policy.py", CHART / "assets/templates/video-chart.html",
                      CHART / "assets/palettes/video-colors.json",
                      CHART / "assets/vendor/d3.v7.9.0.min.js",
                      CHART / "assets/vendor/D3-LICENSE.txt", SKILL / "assets/fonts/space-grotesk.ttf",
                      SKILL / "assets/fonts/OFL.txt"])
    else:
        files.extend(REFERENCE / "scripts" / name for name in (
            "generate_motion.py", "verify_movie.py", "motion_recipe.py", "systems_recipe.py", "narration_poses.py"))
        files.extend(REFERENCE / "assets" / name for name in MOTION_SCRIPTS)
    return key([(p.name, digest(p) if p.is_file() else None) for p in sorted(files)])


def outside_plugin(project):
    if project.resolve().is_relative_to(SKILL.parent):
        raise ValueError("Keep the editable project outside the installed skills.")


def create_kit(project, names=None, sequence=None):
    outside_plugin(project)
    if names and sequence:
        raise ValueError("Choose --kits or --sequence.")
    names = names or SEQUENCES[sequence or "process"]
    available = {p.stem: p for p in KITS.glob("*.json")}
    if not all(name in available for name in names):
        raise ValueError("Choose kit IDs from " + ", ".join(sorted(available)))
    if project.exists() and any(project.iterdir()):
        raise ValueError("Choose a new or empty kit directory to protect existing edits.")
    project.mkdir(parents=True, exist_ok=True)
    if sequence:
        samples = [read(available[name]) for name in names]
        spec = dict(sequence=sequence, titles=[s["title"] for s in samples],
                    focus=samples[-2]["focus"], rows=samples[-1]["rows"])
        if sequence == "process":
            spec["unit"] = samples[-1]["unit"]
        with (project / "film.json").open("x", encoding="utf-8") as stream:
            json.dump(spec, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        return {"manifest": str(project / "film.json"), "sequence": sequence, "data": "illustrative"}
    shots = [f"{i:02d}-{name}.json" for i, name in enumerate(names, 1)]
    for name, filename in zip(names, shots):
        with (project / filename).open("xb") as stream:
            stream.write(available[name].read_bytes())
    with (project / "film.json").open("x", encoding="utf-8") as stream:
        json.dump({"shots": shots}, stream, indent=2)
        stream.write("\n")
    return {"manifest": str(project / "film.json"), "shots": shots, "data": "illustrative"}


def resolve_rows(request, source):
    if not isinstance(request, dict):
        raise ValueError("Expected a brief object.")
    if "data" in request:
        if "rows" in request or not isinstance(request["data"], str):
            raise ValueError("Supply either rows or a local data path.")
        request["rows"] = read_records(source.parent / request.pop("data"))


def expand(spec, manifest):
    """Project one ordered source table into multiple coordinated views."""
    resolve_rows(spec, manifest)
    sequence = spec.get("sequence")
    if not isinstance(sequence, str) or sequence not in SEQUENCES:
        raise ValueError("Choose sequence process or rates.")
    process = sequence == "process"
    allowed = {"sequence", "titles", "rows", "focus"} | ({"unit"} if process else set())
    if set(spec) - allowed:
        raise ValueError("Unexpected sequence fields: " + ", ".join(sorted(set(spec) - allowed)))
    names = SEQUENCES[sequence]
    titles = spec.get("titles", [None] * len(names))
    if (not isinstance(titles, list) or len(titles) != len(names)
            or not all(t is None or isinstance(t, str) for t in titles)):
        raise ValueError(f"Supply {len(names)} optional titles in shot order, or omit titles.")
    rows = spec.get("rows")
    columns = {"item", "before", "after"} if process else {"category", "numerator", "denominator"}
    if (not isinstance(rows, list) or not 2 <= len(rows) <= (5 if process else 8)
            or not all(isinstance(r, dict) and set(r) == columns for r in rows)):
        raise ValueError(f"Expected 2–{5 if process else 8} rows with exactly " + ", ".join(sorted(columns)))
    # Never inherit labels, numbers, units, or focus entities from an example.
    briefs = []
    for name, title in zip(names, titles):
        sample = read(KITS / (name + ".json"))
        brief = dict(intent=sample["intent"], duration=sample["duration"], rows=rows)
        if title and title.strip():
            brief.update(brief=title.strip(), title=title.strip())
        if name in {"tasas", "mejora", "carga"} and "focus" in spec:
            brief["focus"] = spec["focus"]
        if name == "flujo":
            brief["rows"] = [{"source": a["item"], "target": b["item"]} for a, b in zip(rows, rows[1:])]
        elif process:
            brief["unit"] = spec.get("unit")
            if name == "carga":
                brief["rows"] = [{"category": row["item"], "value": row["before"]} for row in rows]
        briefs.append(brief)
    return briefs


def prepare_clip(source, request):
    """Keep footage unchanged until every shot has a valid plan."""
    from film_clip import inspect_clip
    fmt = output_format(request)
    options = {k:v for k,v in request.items() if k not in DEFAULT_KEYS | {"title"}}
    name = options["clip"]
    if not isinstance(name,str) or not name.strip() or "://" in name or name.startswith(("//","\\\\")):
        raise ValueError("clip requires a local movie path.")
    if not isinstance(request.get("title",""),str):
        raise ValueError("The clip title must be text.")
    path = (source.parent / name).resolve(strict=True)
    metadata = inspect_clip(path,options,fmt)
    notes = dict(status="clip", producer="line-world-video", format=fmt, clip=metadata)
    version = key(digest(SKILL/"scripts/film_clip.py"), request, notes)
    return dict(request=request, recipe=None, notes=notes, frames=metadata["frames"], pattern="clip",
                chart=False, picture=version, version=version, clip=path, clip_options=options,
                audio=None, sound=None, data=None, plan=None)


def prepare_still(source, request):
    from film_still import inspect_still
    if not isinstance(request.get("title",""),str):
        raise ValueError("The image preview title must be text.")
    fmt = output_format(request)
    options = {k:v for k,v in request.items() if k not in DEFAULT_KEYS | {"title"}}
    metadata = inspect_still(source.parent,options,fmt)
    notes = dict(status="still",producer="line-world-video",format=fmt,still=metadata)
    version = key(digest(SKILL/"scripts/film_still.py"),request,notes)
    return dict(request=request,recipe=None,notes=notes,frames=metadata["frames"],pattern="still",
                chart=False,picture=version,version=version,still=options,base=source.parent,
                audio=None,sound=None,data=None,plan=None)


def prepare_ocean(request):
    from film_ocean import inspect_ocean
    fmt = output_format(request)
    if not isinstance(request.get("title",""),str):
        raise ValueError("The ocean preview title must be text.")
    options = {k:v for k,v in request.items() if k not in DEFAULT_KEYS | {"title"}}
    metadata = inspect_ocean(options,fmt)
    notes = dict(status="ocean", producer="line-world-video", format=fmt, ocean=metadata)
    inputs = ("film_ocean.py","one_bit_sea.py","ink_movie.py","one_bit_layer.py")
    version = key([digest(SKILL/"scripts"/p) for p in inputs],request,notes)
    return dict(request=request, recipe=None, notes=notes, frames=metadata["frames"], pattern="ocean",
                chart=False, picture=version, version=version, ocean=options,
                audio=None, sound=None, data=None, plan=None)


def prepare_model(request):
    from film_three import inspect_model
    if not isinstance(request.get("title",""),str):
        raise ValueError("The model preview title must be text.")
    options = {k:v for k,v in request.items() if k not in DEFAULT_KEYS | {"title"}}
    source = request.get("three")
    inherited = {k:v for k,v in source.items() if k in FORMAT_KEYS} if isinstance(source,dict) else {}
    fmt = output_format({**inherited,**request})
    metadata = inspect_model(options,fmt)
    notes = dict(status="three",producer="line-world-threejs",format=fmt,three=metadata)
    version = key(request,notes)
    return dict(request=request,recipe=None,notes=notes,frames=metadata["frames"],pattern=metadata["spec"]["scene"],
                chart=False,picture=version,version=version,three=metadata,
                audio=None,sound=None,data=None,plan=None)


def export_media(shot, stage, *, proxy=None):
    stage.mkdir(parents=True,exist_ok=True)
    write_json(stage/"brief.json",shot["request"])
    write_json(stage/"direction.json",shot["notes"])
    movie = stage/"scene.mp4"
    fmt = shot["notes"]["format"]
    if "three" in shot:
        from film_three import render_model
        report = render_model(shot["three"],stage)
        audio = False
    elif "ocean" in shot or "still" in shot:
        if proxy:
            shutil.copyfile(proxy/"scene.mp4",movie)
            report = read(proxy/"scene.qa.json")
        elif "still" in shot:
            from film_still import render_still
            report = render_still(shot["base"],shot["still"],fmt,shot["notes"]["still"],movie)
        else:
            from film_ocean import render_ocean
            report = render_ocean(shot["ocean"],fmt,shot["notes"]["ocean"],movie)
        audio = False
    else:
        from film_clip import render_clip
        report = render_clip(shot["clip"],shot["clip_options"],fmt,shot["notes"]["clip"],movie)
        audio = shot["notes"]["clip"]["audio"]
    if (report["frames"]!=shot["frames"] or any(report[k]!=fmt[k] for k in fmt)
            or report["audio"]!=audio or report["output_sha256"]!=digest(movie)):
        raise ValueError("The exported clip differs from the planned format, duration or sound.")
    write_json(stage/"scene.qa.json",report)
    return report


def prepare(source, engines, request=None, *, defaults=None):
    """Resolve inputs once. The renderer consumes this snapshot, even for external CSV data."""
    request = read(source) if request is None else copy.deepcopy(request)
    if not isinstance(request,dict):
        raise ValueError("Expected a brief object.")
    if defaults:
        conflicts = [key for key in sorted(FORMAT_KEYS & request.keys() & defaults.keys())
                     if request[key] != defaults[key]]
        if conflicts:
            raise ValueError("Shot conflicts with the film format: " + ", ".join(conflicts))
        request = {**defaults, **request}
    if "clip" in request:
        return prepare_clip(source,request)
    if "still" in request:
        return prepare_still(source,request)
    if "ocean" in request:
        return prepare_ocean(request)
    if "three" in request:
        return prepare_model(request)
    resolve_rows(request, source)
    voice = request.get("narration")
    audio = None
    if isinstance(voice, dict) and "audio" in voice:
        path = voice.pop("audio")
        if not isinstance(path, str) or not path.strip():
            raise ValueError("Supply a local audio path.")
        audio = (source.parent / path).resolve(strict=True)
        if not audio.is_file():
            raise ValueError("Expected an audio file.")
    recipe, notes = adapt(request)
    status = notes["status"]
    chart = status == "specialist" and notes["producer"] == "line-world-d3" and bool(notes.get("d3_chart"))
    scene = recipe or notes.get("static_scene")
    cues = notes.get("narration", {})
    if not (chart or scene) or (voice is not None and cues.get("status") != "bound"):
        raise ValueError(notes.get("question") or cues.get("note") or
                         f"This shot requires {notes['producer']}. Resolve the handoff before rendering.")
    if chart:
        data = check_data(dict(notes["d3_chart"]))
        if data.get("kind") == "time-series":
            data.setdefault("revealObservations", True)
        plan = None
        frames = frame_count(data["duration"], notes["format"]["fps"])
        pattern = data.get("encoding", data.get("kind", "comparison"))
    else:
        # Each adapter recipe supplies the full props for a single shot.
        defaults = {s["artifact"]: s["props"] for s in scene["scenes"]}
        plan = compile_recipe(scene, defaults, {"cut"})
        frames = plan["frames"]
        pattern = scene["scenes"][0]["artifact"]
    if chart not in engines:
        engines[chart] = engine(chart)
    picture = key(engines[chart], request, recipe, notes)
    sound = digest(audio) if audio else None
    version = key(picture, sound, digest(SKILL / "scripts/narration_track.py")) if audio else picture
    return dict(request=request, recipe=recipe, notes=notes, frames=frames, pattern=pattern, chart=chart,
                picture=picture, audio=audio, sound=sound, version=version, plan=plan, data=data if chart else None)


def shot_appearance(shot):
    """Expose the producer's actual choice to the planner, preview and final receipt."""
    if shot["chart"]:
        decision = palette_decision(shot["data"])
    elif "three" in shot:
        decision = shot["three"]["paletteDecision"]
    elif "ocean" in shot:
        sea = shot["notes"]["ocean"]
        return dict(palette=sea["colorset"],ink=sea["ink"],paper=sea["paper"])
    elif "still" in shot:
        still = shot["notes"]["still"]
        details = {k:still[k] for k in ("style","ink","paper","credit","source_sha256","warnings") if k in still}
        if "colorset" in still:
            details["palette"] = still["colorset"]
        return details
    else:
        return {}
    return dict(palette=decision["selected"],paletteDecision=decision)


def write_preview(project, shots):
    """Bundle the actual seekable renderers. Include D3 once, even for a long sequence."""
    def script_data(obj):
        return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")

    template = (SKILL / "assets/templates/film-preview.html").read_text(encoding="utf-8")
    motion = ""
    library = ""
    if any(shot["plan"] for shot in shots):
        motion = "\n;\n".join((REFERENCE / "assets" / s).read_text(encoding="utf-8") for s in MOTION_SCRIPTS)
    if any(shot["chart"] for shot in shots):
        vendor = CHART / "assets/vendor"
        library = ("<script>/*\n" + (vendor / "D3-LICENSE.txt").read_text(encoding="utf-8") + "\n*/\n"
                   + (vendor / "d3.v7.9.0.min.js").read_text(encoding="utf-8") + "\n</script>")
    locale = shots[0]["request"].get("locale","es-ES")
    names = PREVIEW_NAMES_EN if locale=="en-US" else PREVIEW_NAMES
    views = []
    for shot in shots:
        request = shot["request"]
        relation = shot["notes"].get("relation")
        title = (request.get("title") or names.get(relation) or names.get(shot["pattern"])
                 or ("Shot" if locale=="en-US" else "Plano"))
        view = dict(title=title, pattern=shot["pattern"], frames=shot["frames"])
        if "clip" in shot or "ocean" in shot or "still" in shot:
            # The preview gets only the selected frames, never the uncut
            # original, its soundtrack or a file URL pointing into the source.
            proxy = shot
            if "clip" in shot:
                options = {**shot["clip_options"],"audio":"mute",**shot["notes"]["format"]}
                proxy = prepare_clip(shot["clip"],{**options,"clip":str(shot["clip"])})
                if proxy["notes"]["clip"]["source_sha256"]!=shot["notes"]["clip"]["source_sha256"]:
                    raise ValueError("The clip changed after planning. Retry the preview.")
            root = project/"previews"/"media"
            saved = reuse(root,proxy["version"],{"scene.mp4","scene.qa.json"})
            if saved is None:
                root.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    stage = Path(tmp)/"media"
                    export_media(proxy,stage)
                    # Keep only the muted proxy and its integrity check.
                    for name in ("direction.json","brief.json"):
                        (stage/name).unlink()
                    saved = publish(stage,root,proxy["version"])
            view["video"] = (saved/"scene.mp4").relative_to(project/"previews").as_posix()
        elif "three" in shot:
            from film_three import model_html
            view.update(html=model_html(shot["three"]),model=True)
        elif shot["chart"]:
            view["html"] = chart_html(shot["data"])
        else:
            view["plan"] = shot["plan"]
        views.append(view)
    payload = script_data({**shots[0]["notes"]["format"], "shots": views, "locale":locale})
    if library:
        payload = ('((film,lib)=>{for(const s of film.shots) if(s.html) '
                   's.html=s.html.replace(\'<script src="d3.min.js"><\\/script>\',()=>lib);return film;})('
                   + payload + "," + script_data(library) + ")")
    html = template.replace("__MOTION_ENGINE__", motion).replace("__FILM_PAYLOAD__", payload).encode()
    folder = project / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    fingerprint = hashlib.sha256(html).hexdigest()
    path = folder / (fingerprint[:24] + ".html")
    if path.exists():
        if digest(path) != fingerprint:
            raise ValueError("The existing preview was edited. Move it before regenerating.")
    else:
        with path.open("xb") as stream:
            stream.write(html)
    return path


def fingerprint(folder):
    return {p.name: digest(p) for p in folder.iterdir() if p.name != "verified.json" and p.is_file()}


def reuse(root, version, required):
    """Ignore partial or altered entries. Never overwrite a user's previous revision."""
    for folder in sorted(root.glob(version[:24] + "*")):
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            record = read(folder / "verified.json")
            if (record["version"] == version and required <= record["files"].keys()
                    and not any(p.is_symlink() for p in folder.iterdir())
                    and record["files"] == fingerprint(folder)):
                return folder
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None


def publish(stage, root, version):
    write_json(stage / "verified.json", {"version": version, "files": fingerprint(stage)})
    target = root / version[:24]
    if target.exists():
        target = root / (target.name + "-" + uuid4().hex[:8])
    stage.rename(target)
    return target


def render(shot, root, pictures):
    version = shot["picture"]
    root.mkdir(parents=True, exist_ok=True)
    if version not in pictures:
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            stage = Path(tmp) / "shot"
            if {"clip","ocean","three","still"} & shot.keys():
                proxy = reuse(root.parent/"previews"/"media",version,{"scene.mp4","scene.qa.json"}) if "ocean" in shot or "still" in shot else None
                export_media(shot,stage,proxy=proxy)
            else:
                request = stage / "brief.json"
                write_json(request, shot["request"])
                result = from_brief(request, stage, prepared=(shot["recipe"], shot["notes"]))
                if result["delivery"] != "rendered":
                    raise ValueError("The producer returned a handoff.")
            qa = read(stage / "scene.qa.json")
            clock = qa["movie"] if shot["chart"] else qa
            if clock["frames"] != shot["frames"] or clock["fps"] != shot["notes"]["format"]["fps"]:
                raise ValueError("The rendered frame clock differs from the plan.")
            pictures[version] = publish(stage, root, version)
    picture = pictures[version]
    if not shot["audio"]:
        return picture
    # Changing only a recording never opens a browser or re-encodes the picture.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "shot"
        stage.mkdir()
        for name in ("scene.mp4", "scene.qa.json"):
            shutil.copyfile(picture / name, stage / name)
        voice = dict(shot["request"]["narration"], audio=shot["audio"].name)
        attach(stage / "scene.mp4", stage / "scene.qa.json", voice, shot["audio"].parent)
        receipt = read(stage / "scene.qa.json")
        if (receipt["narration"]["audio_sha256"] != shot["sound"]
                or receipt["output_sha256"] != digest(stage / "scene.mp4")):
            raise ValueError("The recording or narrated shot changed during export.")
        return publish(stage, root, shot["version"])


def minimum_frames(shot, fps):
    """None means the shot has its own clock. Leave its frames intact."""
    req = shot["request"]
    if any(k in req for k in ("clip","ocean","three","still","narration","totalDuration")) or req.get("conceptRelation")=="breakdown":
        return None
    if shot["chart"]:
        return fps*(6 if shot["pattern"]=="pooled-rate" else 2)
    scene = (shot["recipe"] or shot["notes"]["static_scene"])["scenes"][0]
    props = scene["props"]
    read = clock_frames(max(2.5,words(props)/3),fps)
    if "duration" not in req and scene["id"]!="tabla":
        props = {**props,"duration":.8 if scene["artifact"]=="data-chart" else 1}
    return read+clock_frames(reveal_time(scene["artifact"],props),fps)


def fit_film(shots, timeline, seconds, engines, manifest):
    """Distribute whole frames, keeping clips, speech, and fixed shots untouched."""
    fps = shots[0]["notes"]["format"]["fps"]
    target = frame_count(seconds,fps)
    lengths = [s["frames"] for s in shots]
    total = sum(lengths)
    if total==target:
        return target
    limits = [minimum_frames(s,fps) for s in shots]
    indices = [i for i,v in enumerate(limits) if v is not None]
    if not indices:
        raise ValueError(f"All shots have fixed timing ({total} frames at {fps} fps). Adjust a shot or omit totalDuration.")
    minimum = sum(n if lim is None else lim for n,lim in zip(lengths,limits))
    if target<minimum:
        raise ValueError(f"The film needs at least {minimum} frames at {fps} fps "
                         f"({math.ceil(minimum*1000/fps)/1000:g} s) for its clips, narration and reading holds.")
    # Shorten in proportion to spare frames, expand in proportion to natural
    # length. Largest remainders break ties in source order, never by chance.
    weights = {i:lengths[i]-(limits[i] if target<total else 0) for i in indices}
    budget = abs(target-total)
    weight = sum(weights.values())
    fractions = {i:divmod(budget*weights[i],weight) for i in indices}
    remainder = budget-sum(v[0] for v in fractions.values())
    extra = set(sorted(indices,key=lambda i:-fractions[i][1])[:remainder])
    for i in indices:
        change = fractions[i][0]+int(i in extra)
        if not change:
            continue
        frames = lengths[i]+(change if target>total else -change)
        duration = frames/fps
        if frame_count(duration,fps)>frames:
            duration = math.nextafter(duration,0)
        req = {**shots[i]["request"],"totalDuration":duration}
        try:
            revised = prepare(manifest.parent/timeline[i]["source"],engines,req)
            if revised["frames"]!=frames:
                raise ValueError("The producer could not meet the requested number of frames.")
        except ValueError as exc:
            raise ValueError(f"Shot {i+1}: {exc}") from exc
        shots[i] = revised
    cursor = 0
    for row,shot in zip(timeline,shots):
        row.update(start_frame=cursor,end_frame=cursor+shot["frames"])
        cursor = row["end_frame"]
    if cursor!=target:
        raise ValueError("The retimed shots do not add up to the requested duration.")
    return cursor


def plan_film(manifest, size=None):
    """Prepare all sources before creating a preview, a shot or a delivery folder."""
    spec = read(manifest)
    defaults = {k:spec.pop(k) for k in sorted(DEFAULT_KEYS) if isinstance(spec,dict) and k in spec}
    has_duration = isinstance(spec,dict) and "totalDuration" in spec
    duration = spec.pop("totalDuration") if has_duration else None
    output_format({**defaults,"totalDuration":duration} if has_duration else defaults)
    if size is not None:
        defaults.update(width=size[0],height=size[1])
        output_format(defaults)
    if isinstance(spec, dict) and "sequence" in spec:
        inputs = [(manifest.name, brief) for brief in expand(spec, manifest)]
    elif isinstance(spec, dict) and set(spec) == {"shots"} and isinstance(spec["shots"], list) and spec["shots"]:
        inputs = [(manifest.name, entry) if isinstance(entry,dict) else (entry,None) for entry in spec["shots"]]
    else:
        raise ValueError("film.json needs a sequence or a nonempty shots array of inline objects or local filenames.")
    shots, timeline, errors, engines = [], [], [], {}
    frame = 0
    for index, (filename, brief) in enumerate(inputs, 1):
        try:
            if not isinstance(filename, str) or not filename.strip():
                raise ValueError("Expected a brief filename.")
            current = prepare(manifest.parent / filename, engines, brief, defaults=defaults)
            if shots and current["notes"]["format"] != shots[0]["notes"]["format"]:
                raise ValueError("Shot differs from the first shot. Use one width, height and fps for the film.")
            shots.append(current)
            end = frame + current["frames"]
            clip_info=current["notes"].get("clip")
            timeline.append(dict(shot=index, source=filename, pattern=current["pattern"], start_frame=frame,
                                 end_frame=end, audio=clip_info["audio"] if clip_info else bool(current["audio"])))
            if clip_info:
                timeline[-1].update(source_movie=current["request"]["clip"],source_sha256=clip_info["source_sha256"],
                                    start_s=clip_info["start_s"],end_s=clip_info["end_s"])
            frame = end
        except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
            errors.append(f"Shot {index} ({filename}): {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    fmt = shots[0]["notes"]["format"]
    fps = fmt["fps"]
    if duration is not None:
        frame = fit_film(shots,timeline,duration,engines,manifest)
    for row, shot in zip(timeline, shots):
        row.update(shot_appearance(shot))
    return shots,timeline,fmt


def film(manifest, project, *, plan_only=False, preview=False):
    outside_plugin(project)
    return deliver(project,*plan_film(manifest),plan_only=plan_only,preview=preview)


FRAME_SIZES = {"16:9":(1920,1080), "9:16":(1080,1920), "1:1":(1080,1080), "4:5":(1080,1350)}


def frame_size(value):
    if value in FRAME_SIZES:
        return FRAME_SIZES[value]
    if not re.fullmatch(r"[1-9][0-9]{2,3}[xX×][1-9][0-9]{2,3}",value):
        raise ValueError(f"Unknown format {value!r}. Use 16:9, 9:16, 1:1, 4:5 or WIDTHxHEIGHT.")
    width,height = map(int,re.split("[xX×]",value))
    output_format(dict(width=width,height=height))
    return width,height


def variants(manifest, project, formats, *, plan_only=False, preview=False):
    """Recompose from source at each requested size. Keep one editorial clock."""
    outside_plugin(project)
    sizes = [frame_size(value) for value in formats]
    if not sizes or len(set(sizes))!=len(sizes):
        raise ValueError("Supply one or more distinct output sizes.")
    jobs = {}
    baseline = None
    for width,height in sizes:
        name = f"{width}x{height}"
        dest = project / "formats" / name
        if not dest.resolve().is_relative_to(project.resolve()):
            raise ValueError("The format directory must stay inside the project.")
        try:
            shots,rows,fmt = plan_film(manifest,(width,height))
        except (ValueError,OSError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
        # Re-reading an edited CSV or recording mid-batch must not silently
        # mix two different stories. Compare the adapted inputs before export.
        identity = key(fmt["fps"],[
            ({k:v for k,v in s["request"].items() if k not in {"width","height"}},
             s["frames"],s["sound"],s["notes"].get("clip",{}).get("source_sha256"),
             s["notes"].get("still",{}).get("source_sha256") if s["request"].get("still",{}).get("source") else None)
            for s in shots])
        if baseline is not None and identity!=baseline:
            raise ValueError(f"{name}: the inputs or cut times changed between formats. Retry from unchanged sources.")
        baseline = identity
        jobs[name] = (dest,shots,rows,fmt)
    results = {}
    for name,job in jobs.items():
        try:
            results[name] = deliver(*job,plan_only=plan_only,preview=preview)
        except (ValueError,OSError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
    first = next(iter(results.values()))
    return dict(delivery=first["delivery"],formats=results,frames=first["frames"],fps=first["fps"],
                duration_s=first["frames"]/first["fps"])


def deliver(project,shots,timeline,fmt,*,plan_only=False,preview=False):
    frame = timeline[-1]["end_frame"]
    fps = fmt["fps"]
    if preview:
        path = write_preview(project, shots)
        return dict(delivery="preview", preview=str(path), frames=frame, **fmt, audio=False, shots=timeline)

    root = project / "shots"
    pictures, clips = {}, {}
    for shot in shots:
        if shot["picture"] not in pictures:
            required = {"brief.json", "scene.mp4", "direction.json", "scene.qa.json"}
            if not {"clip","ocean","still"} & shot.keys():
                required.add("data.json" if shot["chart"] else "scene.json")
            if "three" in shot:
                required.update({"scene.html","scene.png"})
            saved = reuse(root, shot["picture"], required)
            if saved:
                pictures[shot["picture"]] = saved
        if shot["audio"] and shot["version"] not in clips:
            saved = reuse(root, shot["version"], {"scene.mp4", "scene.qa.json"})
            if saved and shot["picture"] in pictures:
                clips[shot["version"]] = saved
    clips.update(pictures)
    missing = {s["picture"]: s["frames"] for s in shots if s["picture"] not in pictures}
    def edit_key():
        # A repaired cache entry lives beside the original. Reuse only a timeline
        # pointing at the verified revision, including after a previous repair.
        return key(digest(SKILL / "scripts/film_assembly.py"), timeline, [s["version"] for s in shots])

    def bind_paths():
        for row, shot in zip(timeline, shots):
            row.update(picture=pictures[shot["picture"]].name, clip=clips[shot["version"]].name)

    edits = project / "edits"
    saved = None
    if all(s["version"] in clips for s in shots):
        bind_paths()
        saved = reuse(edits, edit_key(), {"film.mp4", "timeline.json"})
    result = dict(**fmt, frames=frame, duration_s=frame / fps, audio=any(row["audio"] for row in timeline), renders=len(missing),
                  render_frames=sum(missing.values()), shots=timeline, reused_film=bool(saved))
    if plan_only:
        return dict(result, delivery="plan")
    if not result["reused_film"]:
        from film_assembly import assemble
        for row, shot in zip(timeline, shots):
            if shot["audio"] and shot["version"] not in clips:
                try:
                    check_recording(shot["audio"], shot["request"]["narration"], shot["frames"] / fps)
                except ValueError as exc:
                    raise ValueError(f"Shot {row['shot']} ({row['source']}): {exc}") from exc
        movies = []
        for row, shot in zip(timeline, shots):
            if shot["version"] not in clips:
                try:
                    clips[shot["version"]] = render(shot, root, pictures)
                except (ValueError, OSError) as exc:
                    raise ValueError(f"Shot {row['shot']} ({row['source']}): {exc}") from exc
            clip = clips[shot["version"]]
            movies.append(clip / "scene.mp4")
        bind_paths()
        edits.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=edits) as tmp:
            stage = Path(tmp) / "edit"
            stage.mkdir()
            report = assemble(movies, stage / "film.mp4")
            if (report["frames"] != frame or report["fps"] != fps or report.get("audio",result["audio"])!=result["audio"] or
                    any(report.get(k,fmt[k])!=fmt[k] for k in ("width","height")) or
                    report["output_sha256"] != digest(stage / "film.mp4")):
                raise ValueError("The assembled movie does not match the planned clock or export digest.")
            write_json(stage / "timeline.json", {"shots": timeline, "movie": report})
            saved = publish(stage, edits, edit_key())
    record = read(saved / "timeline.json")
    return dict(result, shots=record["shots"], delivery="rendered", movie=str(saved / "film.mp4"),
                receipt=str(saved / "timeline.json"), output_sha256=record["movie"]["output_sha256"])
