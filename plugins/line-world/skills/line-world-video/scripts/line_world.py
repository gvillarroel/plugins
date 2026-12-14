#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Create and rebuild a project-owned, seekable line-world composition."""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import hashlib
import tempfile
from fractions import Fraction
from pathlib import Path
from atlas_story import DEFAULT_ATLAS, coverage, validate_atlas
from attention_contract import DEFAULT_ATTENTION, validate_attention
from video_edit import THEME, validate_theme, theme_css, transaction, setup as setup_editing

SKILL = Path(__file__).resolve().parent.parent
BEATS = ("cloud", "relations", "travel", "compare", "history", "categories", "overview")
DEFAULT = {
    "schemaVersion": 1, "width": 1920, "height": 1080, "fps": 30,
    "palette": "colorset1",
    "paletteReason": "Red guides attention; neutral geometry and direct labels distinguish records.",
    "dataStatus": "synthetic", "unit": "days",
    "presentation": {"contextLabels": {}},
    "attention": copy.deepcopy(DEFAULT_ATTENTION),
    "timing": dict(zip(BEATS, (7, 8, 4, 14, 9, 8, 6))),
    "copy": {"entity": "Stage", "observations": "Observation"},
    "rows": [
        {"id": "intake", "label": "Intake", "before": 18, "after": 12, "trend": [18, 17, 16, 15, 13, 12]},
        {"id": "review", "label": "Review", "before": 14, "after": 8, "trend": [14, 13, 12, 10, 9, 8]},
        {"id": "build", "label": "Build", "before": 24, "after": 16, "trend": [24, 22, 23, 20, 18, 16]},
        {"id": "release", "label": "Release", "before": 10, "after": 6, "trend": [10, 10, 9, 8, 7, 6]}
    ]
}


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate(raw):
    if raw.get("mode") == "atlas":
        return validate_atlas(raw)
    story = copy.deepcopy(raw)
    if story.get("schemaVersion") != 1:
        raise ValueError("schemaVersion must be 1.")
    for key in ("width", "height"):
        if not isinstance(story.get(key), int) or isinstance(story[key], bool) or story[key] < 320 or story[key] % 2:
            raise ValueError(f"{key} must be an even integer of at least 320.")
    if story["width"] * 9 != story["height"] * 16:
        raise ValueError("The starter requires 16:9; adapt the layout for another aspect ratio.")
    if story.get("fps") not in (24, 25, 30, 60):
        raise ValueError("fps must be 24, 25, 30 or 60.")
    if story.get("palette") not in ("colorset1", "colorset2"):
        raise ValueError("palette must be colorset1 or colorset2.")
    if story["palette"] == "colorset2" and not story.get("paletteReason", "").strip():
        raise ValueError("colorset2 requires a paletteReason.")
    if story.get("dataStatus") not in ("synthetic", "supplied"):
        raise ValueError("dataStatus must be synthetic or supplied.")
    if not isinstance(story.get("unit"), str) or not story["unit"].strip():
        raise ValueError("A nonempty unit is required.")
    rows = story.get("rows", [])
    if not 2 <= len(rows) <= 8:
        raise ValueError("The starter requires 2–8 rows.")
    ids, lengths = set(), set()
    for row in rows:
        rid = row.get("id", "")
        if not isinstance(rid, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", rid) or rid in ids:
            raise ValueError("Row IDs must be unique lowercase hyphen-case identifiers.")
        ids.add(rid)
        if not isinstance(row.get("label"), str) or not row["label"].strip() or len(row["label"]) > 22:
            raise ValueError("Row labels must contain 1–22 characters; adapt the layout for longer labels.")
        for key in ("before", "after"):
            if not numeric(row.get(key)) or row[key] < 0:
                raise ValueError(f"{rid}.{key} must be a finite nonnegative number.")
        row.setdefault("trend", [row["before"], row["after"]])
        if not isinstance(row["trend"], list) or len(row["trend"]) < 2 or any(not numeric(v) or v < 0 for v in row["trend"]):
            raise ValueError(f"{rid}.trend requires at least two finite nonnegative observations.")
        lengths.add(len(row["trend"]))
    if len(lengths) != 1:
        raise ValueError("All histories must have the same observation count.")
    copy_values = story.get("copy", {})
    if not isinstance(copy_values, dict):
        raise ValueError("copy must be an object.")
    optional_copy = {
        "before": "Before", "after": "After", "synthetic": "illustrative",
        "observe": "Observe", "select": "Select", "relate": "Relate",
        "compare": "Compare", "explain": "Explain",
    }
    story["copy"] = {**optional_copy, **copy_values}
    for key in (*DEFAULT["copy"], *optional_copy):
        if not isinstance(story["copy"].get(key), str) or not story["copy"][key].strip():
            raise ValueError(f"copy.{key} must be a nonempty string.")
    presentation = story.setdefault("presentation", {})
    if not isinstance(presentation, dict):
        raise ValueError("presentation must be an object.")
    context = presentation.setdefault("contextLabels", {})
    if not isinstance(context, dict) or any(key not in BEATS for key in context):
        raise ValueError("contextLabels must map supported beat IDs to explicitly requested short labels.")
    if any(not isinstance(value, str) or not value.strip() or len(value) > 48 or len(value.split()) > 6 for value in context.values()):
        raise ValueError("Requested context labels must contain 1–6 words and at most 48 characters.")
    start, beats = 0.0, []
    if set(story.get("timing", {})) != set(BEATS):
        raise ValueError("timing must contain exactly the seven supported beat IDs.")
    for key in BEATS:
        duration = story["timing"][key]
        if not numeric(duration) or duration < 2:
            raise ValueError(f"timing.{key} must be at least 2 seconds.")
        beats.append({"id": key, "start": start, "duration": duration, "end": start + duration})
        start += duration
    if story["timing"]["compare"] < 2 + 2 * len(rows):
        raise ValueError("compare must allow 2 seconds plus at least 2 seconds per row.")
    if story["timing"]["history"] < 5:
        raise ValueError("history must allow at least 5 seconds.")
    if abs(start * story["fps"] - round(start * story["fps"])) > 1e-7:
        raise ValueError("Total duration must contain an integral number of frames at the selected fps.")
    story.update(duration=start, beats=beats)
    return validate_attention(story)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def update(project, patch):
    """Merge a bounded story edit, validate, and rebuild with rollback on failure."""
    path=project/'story.json';original=path.read_bytes();raw=json.loads(original.decode('utf-8-sig'))
    def merge(a,b):
        if not isinstance(b,dict):return copy.deepcopy(b)
        result=copy.deepcopy(a) if isinstance(a,dict) else {}
        for key,value in b.items():
            if value is None:result.pop(key,None)
            else:result[key]=merge(result.get(key),value)
        return result
    if not isinstance(patch,dict):raise ValueError('Patch must be a JSON object.')
    candidate=merge(raw,patch);validate(candidate)
    if candidate==raw:return {'ok':True,'changed':False,'rebuilt':False}
    # Keep authored story and generated outputs intact if an asset preflight fails.
    generated=['story.json','story.js','index.html','timing.json','selection.json','coverage.json','theme.json','theme.css']
    snapshots={name:(project/name).read_bytes() if (project/name).is_file() else None for name in generated}
    history=project/'.line-world/history'/ (hashlib.sha256(original).hexdigest()+'.json')
    write_json(history,raw)
    try:
        write_json(path,candidate);result=build(project)
    except Exception:
        for name,value in snapshots.items():
            target=project/name
            if value is None:
                if target.exists():target.unlink()
            else:target.write_bytes(value)
        raise
    return {**result,'changed':True,'rebuilt':True,'previousStory':str(history)}


def local_svg(project, name, namespace):
    target = (project / name).resolve()
    if not target.is_relative_to(project.resolve()) or target.suffix != ".svg":
        raise ValueError("Diagram assets must be SVG files inside the project.")
    svg = target.read_text(encoding="utf-8")
    if re.search(r"<script\b|<foreignObject\b|\son[a-z]+\s*=|(?:href|src)\s*=\s*['\"](?:https?:|javascript:)|@import|url\(['\"]?https?:", svg, re.I):
        raise ValueError("Flatten diagrams to local script-free SVG without foreignObject.")
    svg = svg[svg.index("<svg"):]
    ids = set(re.findall(r'\bid=["\']([^"\']+)["\']', svg))
    for old in sorted(ids, key=len, reverse=True):
        new = namespace + "-" + old
        svg = re.sub(r'(?P<a>\bid=["\'])' + re.escape(old) + r'(?P<b>["\'])', lambda m: m["a"] + new + m["b"], svg)
        svg = re.sub(r'#' + re.escape(old) + r'(?![\w-])', "#" + new, svg)
        svg = re.sub(r'(?P<a>\baria-(?:labelledby|describedby)=["\'])(?P<v>[^"\']+)(?P<b>["\'])', lambda m: m["a"] + " ".join(new if t == old else t for t in m["v"].split()) + m["b"], svg)
    return svg


def build(project):
    story = validate(json.loads((project / "story.json").read_text(encoding="utf-8-sig")))
    theme_path=project/'theme.json'
    options = json.loads(theme_path.read_text(encoding='utf-8-sig')) if theme_path.is_file() else copy.deepcopy(THEME)
    theme = validate_theme({**options, "palette":story["palette"]})
    palette_path=project / "assets/palettes/video-colors.json"
    if not palette_path.is_file():palette_path=project / "assets/palettes/colorsets.json"
    palette = json.loads(palette_path.read_text(encoding="utf-8"))
    story["textOnFill"] = palette["colorsets"][story["palette"]]["textOnFill"]
    story["colorSequence"] = palette["colorsets"][story["palette"]]["sequence"]
    story["icons"] = {}
    for file in sorted((project / "assets/icons").glob("*.svg")):
        svg = file.read_text(encoding="utf-8")
        body = re.sub(r"^.*?<svg[^>]*>|</svg>.*$", "", svg, flags=re.S).strip()
        story["icons"][file.stem] = '<g fill="none" stroke="var(--lw-ink)" stroke-width="var(--lw-line-width)" stroke-linecap="round" stroke-linejoin="round">' + body + '</g>'
    diagram = story.get("assets", {}).get("mermaid")
    if story.get("mode") == "atlas":
        story["diagrams"] = {name: local_svg(project, filename, "atlas-" + name) for name, filename in story["assets"]["diagrams"].items()}
    story["diagramSvg"] = None
    if diagram:
        target = (project / diagram).resolve()
        if not target.is_relative_to(project.resolve()) or target.suffix != ".svg":
            raise ValueError("The Mermaid asset must be an SVG inside the project.")
        svg = target.read_text(encoding="utf-8")
        if re.search(r"<script\b|<foreignObject\b|(?:href|src)\s*=\s*['\"](?:https?:|javascript:)", svg, re.I):
            raise ValueError("Flatten the diagram to local script-free SVG without foreignObject.")
        story["diagramSvg"] = re.sub(r"^.*?(?=<svg)", "", svg, flags=re.S)
    transaction({theme_path:(json.dumps(theme,indent=2)+'\n').encode('utf-8'),project/'theme.css':theme_css(theme).encode('utf-8')})
    (project / "story.js").write_text("window.STORY = " + json.dumps(story, ensure_ascii=False).replace("</", "<\\/") + ";\n", encoding="utf-8")
    index = project / "index.html"
    html = index.read_text(encoding="utf-8")
    values = {"WIDTH": story["width"], "HEIGHT": story["height"], "FPS": story["fps"], "DURATION": story["duration"], "PALETTE": story["palette"]}
    for key, val in values.items():
        html = html.replace(f"__{key}__", str(val))
        attr = "colorset" if key == "PALETTE" else key.lower()
        html = re.sub(rf'(data-{attr}=")[^"]*(")', lambda m: m[1] + str(val) + m[2], html)
    index.write_text(html, encoding="utf-8")
    if story.get("mode") == "atlas":
        inventory = coverage(story)
        write_json(project / "timing.json", {"duration": story["duration"], "fps": story["fps"], "beats": story["beats"], "focusWindows": []})
        write_json(project / "coverage.json", inventory)
        write_json(project / "selection.json", {"dataStatus": story["dataStatus"], "unit": story["unit"], "palette": story["palette"], "paletteReason": story["paletteReason"], "contextLabels": story["presentation"]["contextLabels"], "visibleHeadingsByDefault": False, "layout": "full-frame-partitions", "audio": "silent", "coverage": inventory})
        return {"ok": True, "project": str(project), "duration": story["duration"], "frameCount": round(story["duration"]*story["fps"]), "palette": story["palette"], "mermaidFamilies": len(inventory["mermaidFamilies"]), "d3Forms": len(inventory["d3Forms"])}
    compare = next(b for b in story["beats"] if b["id"] == "compare")
    span = (compare["duration"] - 2) / len(story["rows"])
    focus = [{"rowId": row["id"], "start": compare["start"] + 2 + i * span, "end": compare["start"] + 2 + (i + 1) * span, "before": row["before"], "after": row["after"]} for i, row in enumerate(story["rows"])]
    write_json(project / "timing.json", {"duration": story["duration"], "fps": story["fps"], "beats": story["beats"], "focusWindows": focus})
    write_json(project / "selection.json", {"dataStatus": story["dataStatus"], "unit": story["unit"], "palette": story["palette"], "paletteReason": story.get("paletteReason"), "question": "How do paired values and histories differ by entity?", "views": ["source-table", "fixed-domain-paired-bars", "fixed-domain-histories", "proportional-partition"], "contextLabels": story["presentation"]["contextLabels"], "visibleHeadingsByDefault": False, "diagramProducer": "Mermaid" if diagram else "Original SVG fallback", "audio": "silent"})
    return {"ok": True, "project": str(project), "duration": story["duration"], "frameCount": round(story["duration"] * story["fps"]), "palette": story["palette"]}


def verify_delivery(stage, *, chart, direction=None):
    """Check the producer's receipt against the exact files about to be published."""
    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    movie = stage / "scene.mp4"
    try:
        receipt = json.loads((stage / "scene.qa.json").read_text(encoding="utf-8-sig"))
        if not isinstance(receipt, dict) or not movie.stat().st_size or receipt.get("output_sha256") != digest(movie):
            raise ValueError("the movie is empty or its digest differs")
        if chart:
            checks = receipt["checks"]
            if (receipt["ok"] is not True or checks["sourceMatchesScene"] is not True
                    or checks["sourceValues"] is not True or not all(v is True for v in checks.values())):
                raise ValueError("the chart failed its source or layout checks")
            frames = receipt["movie"]["frames"]
        else:
            frames = receipt["frames"]
            if receipt["decoded"]["frames"] != frames or receipt["recipe_sha256"] != digest(stage / "scene.json"):
                raise ValueError("the recipe or decoded frame count differs")
        if type(frames) is not int or frames <= 0:
            raise ValueError("the producer did not verify any frames")
        if direction and "format" in direction:
            fmt = direction["format"]
            clock = receipt["movie"] if chart else receipt
            size = receipt["viewport"] if chart else [receipt["width"],receipt["height"]]
            if clock["fps"] != fmt["fps"] or size != [fmt["width"],fmt["height"]]:
                raise ValueError("the exported viewport or fps differs from the brief")
            if chart and frames != math.ceil(Fraction(str(direction["d3_chart"]["duration"])) * fmt["fps"]):
                raise ValueError("the frame count differs from the chart duration")
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ValueError(f"Cannot confirm scene.qa.json for this movie: {exc}") from exc
    return receipt["output_sha256"]


def producer_command(script):
    # Use the pinned environment by default. Offline workstations may already
    # have the renderer installed but no uv cache or network connection.
    if os.environ.get("UV_OFFLINE","").lower() in {"1","true"} or not shutil.which("uv"):
        from importlib.metadata import PackageNotFoundError, version
        try:
            pw = tuple(map(int,version("playwright").split(".")[:2]))
            if ((script.name=="video_chart.py" and (1,51)<=pw<(2,0)) or
                    (script.name=="three_shot.py" and (1,51)<=pw<(2,0) and 11<=int(version("Pillow").split(".")[0])<13) or
                    (version("playwright")=="1.61.0" and 10<=int(version("Pillow").split(".")[0])<13)):
                return [sys.executable,str(script)]
        except (PackageNotFoundError,ValueError):
            pass
        if not shutil.which("uv"):
            raise ValueError(f"Install uv or the dependencies listed in {script.name} before rendering.")
    return ["uv", "run", "--script", str(script)]


def from_brief(request, project, *, prepared=None):
    """Turn a viewer question and its records into a specialist handoff or a verified movie."""
    request = request.resolve(strict=True)
    producer = SKILL.parent / "reference-motion" / "scripts"
    adapter = producer / "adapt_motion.py"
    if not adapter.is_file():
        raise ValueError("Run from-brief from the installed line-world plugin so its reference-motion producer is available.")
    project.mkdir(parents=True, exist_ok=True)
    direction, recipe, movie, qa = "direction.json", "scene.json", "scene.mp4", "scene.qa.json"
    def check_destinations(names):
        occupied = [name for name in names if (project / name).exists()]
        if occupied:
            raise ValueError("Choose an output directory with unused scene paths: " + ", ".join(occupied))
    check_destinations([direction])
    with tempfile.TemporaryDirectory(dir=project, prefix=".line-world-") as temporary:
        stage = Path(temporary)
        def run(command):
            process = subprocess.run(command, cwd=stage, capture_output=True,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            if process.returncode:
                diagnostic = (process.stderr or process.stdout).decode("utf-8", errors="replace").strip()
                raise ValueError(diagnostic or f"Producer exited with code {process.returncode}")
        clip_result = None
        if prepared is None:
            incoming = json.loads(request.read_text(encoding="utf-8-sig"))
        if prepared is None and isinstance(incoming,dict) and ({"clip","ocean","three","still"} & incoming.keys()):
            from brief_film import prepare,export_media
            model_files = ["scene.json","scene.html","scene.png"] if "three" in incoming else []
            check_destinations([direction,movie,qa,*model_files])
            clip_result = export_media(prepare(request,{},incoming),stage)
        elif prepared is None:
            run([sys.executable, str(adapter), str(request), "--out", recipe, "--report", direction])
        else:
            # A film has already adapted every shot before starting the first browser.
            scene, notes = prepared
            write_json(stage / direction, notes)
            if scene:
                write_json(stage / recipe, scene)
        report = json.loads((stage / direction).read_text(encoding="utf-8-sig"))
        status = report["status"]
        if status not in {"recipe", "specialist", "static", "needs-input"} and clip_result is None:
            raise ValueError(f"Unknown adaptation status: {status}")
        outputs = [direction]
        cue_status=report.get("narration",{}).get("status")
        if clip_result:
            outputs.extend([movie,qa,*model_files])
        elif status == "static" and report.get("static_scene"):
            outputs.extend([recipe,"scene.png",movie,qa])
            check_destinations(outputs)
            write_json(stage / recipe, report["static_scene"])
            renderer = [*producer_command(producer / "generate_motion.py"),"render",recipe]
            run([*renderer,"scene.png"])
            run([*renderer,movie,"--report",qa])
        elif status == "recipe" and cue_status!="handoff":
            outputs.extend([recipe, movie, qa])
            check_destinations(outputs)
            run([*producer_command(producer / "generate_motion.py"),
                 "render", recipe, movie, "--report", qa])
        elif status == "specialist" and cue_status!="handoff" and report.get("producer") == "line-world-d3" and report.get("d3_chart"):
            outputs.extend(["data.json", "scene.html", "d3.min.js", "D3-LICENSE.txt",
                            "scene.svg", "scene.png", movie, qa])
            check_destinations(outputs)
            chart = producer_command(SKILL.parent / "line-world-d3/scripts/video_chart.py")
            chart_input = dict(report["d3_chart"])
            if chart_input.get("kind") == "time-series":
                chart_input.setdefault("revealObservations", True)
            write_json(stage / "chart-input.json", chart_input)
            run([*chart, "build", "--data", "chart-input.json", "--project", "."])
            fmt = report.get("format",dict(width=1280,height=720,fps=24))
            run([*chart, "export", "--project", ".", "--width", str(fmt["width"]), "--height", str(fmt["height"]),
                 "--fps", str(fmt["fps"]),
                 "--svg", "scene.svg", "--screenshot", "scene.png", "--mp4", movie, "--receipt", qa])
        if movie in outputs:
            movie_sha = (clip_result["output_sha256"] if clip_result else
                         verify_delivery(stage, chart=recipe not in outputs, direction=report))
        if movie in outputs and cue_status=="bound":
            voice=json.loads(request.read_text(encoding="utf-8-sig"))["narration"]
            if voice.get("audio"):
                from narration_track import attach
                attach(stage/movie,stage/qa,voice,request.parent)
                movie_sha = verify_delivery(stage, chart=recipe not in outputs, direction=report)
        published = []
        try:
            for name in outputs:
                target = project / name
                with (stage / name).open("rb") as source, target.open("xb") as dest:
                    published.append(target)
                    shutil.copyfileobj(source, dest)
        except BaseException:
            for target in published:
                target.unlink()
            raise
    delivery = "rendered" if movie in outputs else "handoff" if status in {"static","specialist"} else status
    result = {"status": status, "delivery":delivery, "producer": report.get("producer"), "direction": str(project / direction),
            "movie": str(project / movie) if movie in outputs else None,
            "outputs": [str(path) for path in published]}
    if movie in outputs:
        result.update(receipt=str(project / qa), output_sha256=movie_sha)
    else:
        result["next_step"] = (report.get("question") or report.get("narration", {}).get("note")
                               or f"Consulta {direction} y completa el plano con {report['producer']}.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Para un vídeo breve con tus datos, copia un JSON de assets/examples/briefs/ "
        "y ejecuta from-brief solicitud.json --project plano."))
    parser.add_argument("command", choices=("init", "build", "validate", "update", "route", "from-brief", "kit", "film", "explain"))
    parser.add_argument("request", nargs="?", help="Request for route, brief JSON, explain story or film manifest.")
    starter = parser.add_mutually_exclusive_group()
    starter.add_argument("--kits", nargs="+", help="kit only. Copy these example IDs in order.")
    starter.add_argument("--sequence", choices=("process", "rates"), help="kit only. Derive several shots from one table.")
    starter.add_argument("--example", help="kit: a gallery ID. explain: requisitos, componentes, reintentos, eventos, rendimiento, capacidad, frontera or canales.")
    parser.add_argument("--formats", nargs="+", help="film only. Recompose from source for 16:9, 9:16, 4:5, 1:1 or explicit WIDTHxHEIGHT sizes.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="Validate a film, brief or architecture story without rendering.")
    mode.add_argument("--preview", action="store_true", help="Write an offline HTML player. The explain preview includes the measured voice.")
    mode.add_argument("--draft", action="store_true", help="explain only. Create an editable story without generating audio.")
    mode.add_argument("--list", action="store_true", help="explain only. List example questions, views and palettes.")
    parser.add_argument("--project", type=Path, help="Output folder. Optional for route and for from-brief/explain --plan with explicit input.")
    parser.add_argument("--story", type=Path, help="init only. For a film, pass the manifest directly after film.")
    parser.add_argument("--patch", type=Path, help="JSON merge patch for update; arrays replace complete arrays.")
    parser.add_argument("--layout", choices=("linked", "atlas"), help="init only. Choose the linked-data starter or the full-frame multi-view atlas.")
    args = parser.parse_args()
    try:
        if args.list:
            if args.command != "explain" or any(v is not None for k, v in vars(args).items()
                                                if k not in ("command", "plan", "preview", "draft", "list")):
                raise ValueError("Use explain --list on its own.")
            from architecture import catalog
            print(json.dumps(catalog(), ensure_ascii=True, indent=2))
            return 0
        if args.formats and args.command != "film":
            raise ValueError("Use --formats only with film.")
        if args.story is not None and args.command != "init":
            raise ValueError("Use --story only with init. Select a film with film MANIFEST.json --project FOLDER.")
        if args.layout is not None and args.command != "init":
            raise ValueError("Use --layout only with init.")
        if args.patch is not None and args.command != "update":
            raise ValueError("Use --patch only with update.")
        if args.command == "explain":
            from architecture import explain
            if args.kits or args.sequence:
                raise ValueError("Use --kits and --sequence only with kit.")
            result = explain(args.project, args.request, args.example, plan_only=args.plan, preview=args.preview, draft=args.draft)
            # Keep piped JSON readable across Windows console code pages.
            print(json.dumps(result, ensure_ascii=True))
            return 0
        if args.draft:
            raise ValueError("Use --draft only with explain.")
        if ((args.plan or args.preview) and args.command not in {"film","from-brief"}) or ((args.kits or args.sequence or args.example is not None) and args.command != "kit"):
            raise ValueError("Use --plan or --preview with film or from-brief and --kits, --sequence or --example with kit.")
        if args.command == "route":
            from request_route import route
            print(json.dumps(route(args.request or ""),ensure_ascii=False,indent=2))
            return 0
        if not args.project and not (args.command=="from-brief" and args.plan):
            raise ValueError("Supply --project for this command.")
        project = args.project.resolve() if args.project else None
        if args.request: args.request = Path(args.request)
        if args.command in {"kit", "film"}:
            from brief_film import create_kit, film, variants
            if args.command == "kit":
                if args.request:
                    raise ValueError("Use kit --kits ID ... to select the shots.")
                if args.example is not None:
                    from video_gallery import start_example
                    result = start_example(project, args.example)
                else:
                    result = create_kit(project, args.kits, args.sequence)
            elif args.formats:
                result = variants(args.request or project / "film.json", project, args.formats,
                                  plan_only=args.plan, preview=args.preview)
            else:
                result = film(args.request or project / "film.json", project, plan_only=args.plan, preview=args.preview)
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "from-brief":
            if not args.request:
                raise ValueError("from-brief requires the input request JSON.")
            if args.plan or args.preview:
                from brief_film import prepare, write_preview, outside_plugin, shot_appearance
                shot = prepare(args.request,{})
                result = dict(delivery="plan",**shot["notes"]["format"],frames=shot["frames"],
                              duration_s=shot["frames"]/shot["notes"]["format"]["fps"],pattern=shot["pattern"],
                              producer=shot["notes"]["producer"],audio=shot["notes"].get("clip",{}).get("audio",bool(shot["audio"])))
                result.update(shot_appearance(shot))
                if args.preview:
                    outside_plugin(project)
                    result.update(delivery="preview",preview=str(write_preview(project,[shot])),audio=False)
                print(json.dumps(result,ensure_ascii=False))
                return 0
            print(json.dumps(from_brief(args.request, project), ensure_ascii=False))
            return 0
        if args.request:
            raise ValueError("The positional input request belongs to from-brief or film.")
        if args.command=='update':
            if not args.patch:raise ValueError('update requires --patch.')
            print(json.dumps(update(project,json.loads(args.patch.read_text(encoding='utf-8-sig'))),ensure_ascii=False));return 0
        if args.command == "init":
            raw = json.loads(args.story.read_text(encoding="utf-8-sig")) if args.story else (DEFAULT_ATLAS if args.layout == "atlas" else DEFAULT)
            if args.story and args.layout and isinstance(raw, dict) and (raw.get("mode")=="atlas") != (args.layout=="atlas"):
                raise ValueError("The supplied --story and --layout select different layouts.")
            validate(raw)
            if project.exists() and any(project.iterdir()):
                raise ValueError("Refusing to replace a nonempty project; use build for existing projects.")
            project.mkdir(parents=True, exist_ok=True)
            for name in ("index.html", "preview.html", "scene.js"):
                source_name = "atlas-scene.js" if name == "scene.js" and raw.get("mode") == "atlas" else name
                shutil.copyfile(SKILL / "assets/templates" / source_name, project / name)
            for name in ("vendor", "fonts", "icons", "palettes", "runtime"):
                shutil.copytree(SKILL / "assets" / name, project / "assets" / name)
            if raw.get("mode") == "atlas":
                shutil.copytree(SKILL / "assets/diagrams", project / "assets/diagrams")
            (project / "scripts").mkdir()
            for name in ("hf.ts", "local-runtime.ts"):
                shutil.copyfile(SKILL / "assets/templates" / name, project / "scripts" / name)
            for source, destination in (("line_world.py", "story.py"), ("atlas_story.py", "atlas_story.py"), ("attention_contract.py", "attention_contract.py"), ("video_edit.py", "video_edit.py")):
                shutil.copyfile(SKILL / "scripts" / source, project / "scripts" / destination)
            write_json(project / "story.json", raw)
            write_json(project / "package.json", {"name": "line-world-film", "private": True, "type": "module", "dependencies": {"hyperframes": "0.8.111"}})
        if args.command == "validate":
            story = validate(json.loads((project / "story.json").read_text(encoding="utf-8-sig")))
            result = {"ok": True, "duration": story["duration"], "rows": len(story["rows"])}
        else:
            result = build(project)
            if args.command=='init':setup_editing(project)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
