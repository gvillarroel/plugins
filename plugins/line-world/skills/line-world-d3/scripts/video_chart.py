#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Build, seek and export a measured offline D3 comparison or dated series."""
import argparse
import base64
from datetime import date
from fractions import Fraction
import hashlib
from html import escape
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from palette_policy import resolve_palette

SKILL = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL / "assets/templates/video-chart.html"
COLORSETS = json.loads((SKILL / "assets/palettes/video-colors.json").read_text(encoding="utf-8"))["colorsets"]


def palette_decision(data):
    """A threshold touching the trace needs its own paint, distinct from the progress rail."""
    requested = data.get("colorset", "auto")
    if requested not in ("auto", *COLORSETS):
        raise ValueError("Choose auto, colorset1 or colorset2.")
    count = 2
    if "threshold" in data:
        target = data["threshold"]["value"]
        points = [row["value"] for row in data["observations"]]
        # Missing intervals contain no segment, even if their ends straddle the target.
        if target in points or any(a is not None and b is not None and min(a,b) < target < max(a,b)
                                   for a,b in zip(points, points[1:])):
            count += 1
    return resolve_palette(requested, COLORSETS, count)


def chart_palette(data):
    decision = palette_decision(data)
    roles = COLORSETS[decision["selected"]]["roles"]
    secondary = roles.get("secondary", roles["secondaryHighlight"])
    rail = secondary
    if decision["requested"] == "auto" or decision["selected"] == "colorset1":
        secondary, rail = decision["colors"][1], decision["colors"][-1]
    return dict(paper=roles["surface"], ink=roles["ink"], red=roles["primary"],
                muted=roles["secondaryHighlight"], rule=roles["line"], rail=rail,
                reference=secondary,
                comparison=decision["colors"][1])


def percentage(part, total):
    """Keep exact integer ratios until the final half-even rounding step."""
    if part is None or not total:
        return None
    return Fraction(100 * int(part), int(total))


def display_rate(rate):
    return None if rate is None else float(round(rate, 2))


def pooled_summary(data):
    if data.get("encoding") != "pooled-rate":
        return None
    rows = data["records"]
    rates = [percentage(row["numerator"], row["denominator"]) for row in rows]
    mean = None if None in rates else sum(rates) / len(rates)
    result = percentage(sum(row["numerator"] for row in rows), sum(row["denominator"] for row in rows))
    # Equality in the displayed mean also requires every displayed addend to be exact.
    return {"mean": display_rate(mean), "result": display_rate(result),
            "meanExact": mean is not None and all(r == round(r, 2) for r in [*rates, mean]),
            "resultExact": result is not None and result == round(result, 2)}


def check_data(raw):
    if not isinstance(raw, dict):
        raise ValueError("Provide a JSON object.")
    def label(key, limit, obj=raw):
        value = obj.get(key)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"{key} must contain 1–{limit} characters.")

    def identifier(value):
        if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", value):
            raise ValueError("Use lowercase entity IDs starting with a letter.")
        return value

    def observation(row):
        if "value" not in row:
            raise ValueError("Provide a value or explicit null for each observation.")
        v = row["value"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (float, int))
                              or not math.isfinite(v) or abs(v) > 1e9):
            raise ValueError("Provide a finite value in [-1e9, 1e9], or null.")

    label("unit", 48)
    if "title" in raw:
        label("title", 84)
    if "signed" in raw and not isinstance(raw["signed"], bool):
        raise ValueError("signed must be true or false.")
    if "locale" in raw and not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", str(raw["locale"])):
        raise ValueError("Use a language tag such as es-ES or en-US.")
    duration = raw.setdefault("duration", 8)
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration < 2:
        raise ValueError("Duration must be finite and at least two seconds.")
    kind = raw.get("kind", "comparison")
    if "threshold" in raw:
        reference = raw["threshold"]
        if (kind != "time-series" or not isinstance(reference, dict)
                or set(reference) != {"label", "value"} or reference["value"] is None):
            raise ValueError("A time series threshold needs a label and a numeric value in the series unit.")
        label("label", 32, reference)
        observation(reference)
    if kind == "comparison":
        encoding = raw.get("encoding")
        if encoding not in (None, "rate-comparison", "paired-change", "pooled-rate"):
            raise ValueError("Unknown comparison encoding.")
        if encoding == "pooled-rate" and (duration < 6 or "focus" in raw):
            raise ValueError("The pooled comparison needs all groups and at least six seconds.")
        rows = raw.get("records")
        if not isinstance(rows, list) or not 2 <= len(rows) <= 8:
            raise ValueError("Provide 2–8 comparison records.")
        ids = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Records must be objects.")
            key = identifier(row.get("id"))
            if key in ids:
                raise ValueError("Comparison IDs must be unique.")
            ids.add(key)
            label("label", 48, row)
            observation(row)
            if encoding == "paired-change":
                for endpoint in ("before", "after"):
                    if endpoint not in row:
                        raise ValueError("Include both endpoints or an explicit null.")
                    observation({"value":row[endpoint]})
                if row["after"] != row["value"]:
                    raise ValueError("The displayed endpoint must equal the final observation.")
            if encoding in ("rate-comparison", "pooled-rate"):
                for field in ("numerator", "denominator"):
                    if field not in row:
                        raise ValueError("Include the two source counts or explicit nulls.")
                    n = row[field]
                    observation({"value":n})
                    if n is not None and (n < 0 or int(n) != n):
                        raise ValueError("Counts must be nonnegative integers.")
                part, total = row["numerator"], row["denominator"]
                if encoding == "pooled-rate" and (part is None or total is None):
                    raise ValueError("Both counts are required for every group in a pooled rate.")
                if part is not None and total is not None and part > total:
                    raise ValueError("The numerator must be part of its denominator.")
                expected = display_rate(percentage(part, total))
                if raw["unit"] != "%" or row["value"] != expected:
                    raise ValueError("The displayed percentage must match the two counts.")
        if "focus" in raw and (not isinstance(raw["focus"], str) or raw["focus"] not in ids):
            raise ValueError("The focus must be a known entity ID.")
        if "focusCues" in raw:
            cues = raw["focusCues"]
            if encoding == "pooled-rate" or not isinstance(cues, list) or not cues:
                raise ValueError("Provide one or more focus cues for a simple, rate or paired comparison.")
            previous_end = 0
            for cue in cues:
                if (not isinstance(cue, dict) or set(cue) != {"target", "start", "end"}
                        or not isinstance(cue["target"], str) or cue["target"] not in ids):
                    raise ValueError("Each focus cue needs a known row, start and end.")
                start, end = cue["start"], cue["end"]
                if (any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end))
                        or not previous_end <= start < end <= duration):
                    raise ValueError("Focus intervals must be ordered, disjoint and within the scene.")
                previous_end = end
    elif kind == "time-series":
        if "focusCues" in raw:
            raise ValueError("Row focus cues require a comparison.")
        if raw.get("encoding") is not None:
            raise ValueError("Comparison encodings cannot be used on a time series.")
        if "revealObservations" in raw and not isinstance(raw["revealObservations"], bool):
            raise ValueError("revealObservations must be true or false.")
        if "id" in raw:
            identifier(raw["id"])
        rows = raw.get("observations")
        if not isinstance(rows, list) or not 2 <= len(rows) <= 2000:
            raise ValueError("Provide 2–2000 observations.")
        numeric_time = "timeUnit" in raw
        if numeric_time:
            label("timeUnit", 48)
        coordinates = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("Observations must be objects.")
            if numeric_time:
                t = row.get("t")
                if "date" in row or isinstance(t, bool) or not isinstance(t, (int, float)) or not -sys.float_info.max <= t <= sys.float_info.max:
                    raise ValueError("A numeric time axis requires a finite t on every observation.")
                coordinates.append(float(t))
            else:
                if "t" in row or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("date"))):
                    raise ValueError("Provide ISO dates, or numeric t coordinates with a timeUnit.")
                coordinates.append(date.fromisoformat(row["date"]))
            observation(row)
        if coordinates != sorted(set(coordinates)):
            raise ValueError("Observation times must be unique and increasing.")
        if numeric_time and not math.isfinite(coordinates[-1] - coordinates[0]):
            raise ValueError("The time span must fit a finite numeric axis.")
        if all(row["value"] is None for row in rows):
            raise ValueError("A trend needs at least one observed value.")
    else:
        raise ValueError("kind must be comparison or time-series.")
    palette_decision(raw)
    return raw


def browser_path():
    cache = Path(os.environ.get("LOCALAPPDATA",str(Path.home()/".cache"))) / "ms-playwright"
    cached = sorted(cache.glob("chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe"),
                    key=lambda p:int(p.parts[-3].split("-")[-1]), reverse=True)
    options = [os.environ.get("LINE_WORLD_BROWSER"), *map(str,cached), "C:/Program Files/Google/Chrome/Application/chrome.exe",
               "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/chromium", "/usr/bin/google-chrome"]
    return next((p for p in options if p and Path(p).is_file()), None)


def chart_html(data):
    fonts = SKILL.parent/"line-world-video/assets/fonts"
    font_markup = ""
    if (fonts/"space-grotesk.ttf").is_file() and (fonts/"OFL.txt").is_file():
        font = base64.b64encode((fonts/"space-grotesk.ttf").read_bytes()).decode("ascii")
        licence = escape((fonts/"OFL.txt").read_text(encoding="utf-8"))
        font_markup = (f'<metadata id="chart-font-license">{licence}</metadata>'
                       '<style>@font-face{font-family:ChartSpace;font-style:normal;font-weight:300 700;'
                       f"src:url(data:font/ttf;base64,{font}) format('truetype')}}</style>")
    template=TEMPLATE.read_text(encoding="utf-8").replace("__CHART_FONT__",font_markup)
    template=template.replace("__POOL__", json.dumps(pooled_summary(data)))
    template=template.replace("__PALETTE__", json.dumps(chart_palette(data)))
    template=template.replace("__SELECTION__", json.dumps(palette_decision(data)))
    return template.replace("__DATA__", json.dumps(data, indent=2).replace("<","\\u003c"))


def build_project(project, data):
    if (project/"scene.html").exists():
        raise ValueError("Refusing to overwrite an existing scene.")
    project.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SKILL/"assets/vendor/d3.v7.9.0.min.js", project/"d3.min.js")
    shutil.copyfile(SKILL/"assets/vendor/D3-LICENSE.txt", project/"D3-LICENSE.txt")
    (project/"data.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
    (project/"scene.html").write_text(chart_html(data), encoding="utf-8")


def standard_project(project, data):
    """Only the bundled, clock-driven chart paints exclusively inside .content."""
    return ((project/"d3.min.js").is_file() and (project/"scene.html").read_text(encoding="utf-8") == chart_html(data)
            and (project/"d3.min.js").read_bytes() == (SKILL/"assets/vendor/d3.v7.9.0.min.js").read_bytes())


def update_project(project):
    """Rebuild a stock scene after a data.json edit, preserving the editable source and existing exports."""
    data = check_data(json.loads((project / "data.json").read_text(encoding="utf-8-sig")))
    scene = project / "scene.html"
    original = scene.read_text(encoding="utf-8")
    # Compare with the complete previous render, never execute a scene to discover its data.
    try:
        previous, _ = json.JSONDecoder().raw_decode(original.partition("const data = ")[2])
        stock = not scene.is_symlink() and standard_project(project, check_data(previous))
    except (ValueError, TypeError):
        stock = False
    if not stock:
        raise ValueError("This scene or D3 bundle was customized or built with another template. "
                         "Build from data.json in a new directory to preserve it.")
    updated = chart_html(data)
    if updated != original:
        with tempfile.TemporaryDirectory(dir=project) as scratch:
            candidate = Path(scratch) / "scene.html"
            candidate.write_text(updated, encoding="utf-8")
            if scene.read_text(encoding="utf-8") != original:
                raise ValueError("The scene changed while updating. Review your edits and retry.")
            candidate.replace(scene)
    return data, updated != original


def frame_count(duration, fps):
    """Include a partial final frame without adding a tick for binary rounding."""
    if type(fps) is not int or not 1 <= fps <= 60:
        raise ValueError("Use an integer frame rate between 1 and 60 fps.")
    return math.ceil(Fraction(str(duration)) * fps)


def capture_plan(page, frames, fps):
    """Keep motion and the first frame of each distinct reading pose on the original clock."""
    # Limit both the browser's seek loop and the plan transferred over Playwright.
    # Longer recordings can stream frame by frame without a precomputed list.
    if frames > 18_000:
        return range(frames), []
    starts = page.evaluate("""([frames,fps])=>{
        const content=document.querySelector('#stage .content'), keep=[];
        let previous=null;
        for(let i=0;i<frames;i++){
            const state=renderAt(i/fps);
            // Keep every moving frame. Comparing the settled chart inside the browser
            // also catches cuts between reading poses, including the pooled result.
            const pose=state.phase==='reading'?content.innerHTML:null;
            if(pose===null || pose!==previous) keep.push(i);
            previous=pose;
            if(VIDEO_DATA.kind==='time-series' && pose!==null) break;
        }
        return keep;
    }""", [frames, fps])
    # Restore the held ticks after decoding and color conversion. The input time
    # base is exactly 1/fps, so no floating-point durations or resampling are needed.
    jumps = [(i, b-a-1) for i,(a,b) in enumerate(zip(starts, starts[1:]), 1) if b > a+1]
    if len(jumps) > 128:  # Bound expression depth for long lists of recorded narration cues.
        return range(frames), []
    filters = []
    if jumps:
        offsets = "".join(f"+{gap}*gte(N\\,{i})" for i, gap in jumps)
        filters.extend(["setpts=N"+offsets, f"fps={fps}"])
    tail = frames-starts[-1]-1
    if tail:
        filters.append(f"tpad=stop_mode=clone:stop={tail}")
    return starts, ["-vf", ",".join(["format=yuv420p", *filters])] if filters else []


def export_movie(page, target, duration, fps, *, standard=False):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("--mp4 requires FFmpeg on the PATH.")
    target.parent.mkdir(parents=True, exist_ok=True)
    frames = frame_count(duration, fps)
    starts, filters = capture_plan(page, frames, fps) if standard else (range(frames), [])
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        movie = Path(folder)/"render.mp4"
        progress = Path(folder)/"progress.txt"
        cmd = [ffmpeg, "-v", "error", "-f", "image2pipe", "-framerate", str(fps), "-c:v", "png",
               "-i", "-", "-an", *filters, "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p",
               "-progress", str(progress),
               "-movflags", "+faststart", str(movie)]
        process = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        session = None
        try:
            if standard:
                session = page.context.new_cdp_session(page)
            for i in starts:
                page.evaluate("t=>{renderAt(t)}", i/fps)
                if session:
                    image = session.send("Page.captureScreenshot", {"format":"png", "optimizeForSpeed":True})
                    process.stdin.write(base64.b64decode(image["data"]))
                else:
                    process.stdin.write(page.screenshot(type="png"))
            process.stdin.close()
            if process.wait():
                raise ValueError("FFmpeg failed while encoding the chart.")
            encoded = re.findall(r"^frame= *(\d+)$", progress.read_text(encoding="utf-8"), re.MULTILINE)
            if not encoded or int(encoded[-1]) != frames:
                raise ValueError("FFmpeg encoded a different number of frames than the chart clock.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if session:
                session.detach()
        movie.replace(target)
    return {"frames":frames,"fps":fps,"captures":len(starts),"heldFrames":frames-len(starts)}


def export(a, project, data):
    from playwright.sync_api import sync_playwright
    if a.width < 1 or a.height < 1 or (a.at is not None and not 0 <= a.at <= data["duration"]):
        raise ValueError("Use positive dimensions and a frame time inside the scene.")
    expected_frames = frame_count(data["duration"], a.fps)
    if a.mp4 and (a.width % 2 or a.height % 2):
        raise ValueError("MP4 needs even dimensions.")
    at = data["duration"] if a.at is None else a.at
    standard = bool(a.mp4 and standard_project(project, data))
    args = ["--disable-gpu"]
    if standard:
        # renderAt owns the clock. A headless capture need not wait for display refresh.
        args.extend(["--disable-frame-rate-limit", "--disable-gpu-vsync"])
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=browser_path(), headless=True, args=args)
        page = browser.new_page(viewport={"width":a.width,"height":a.height})
        errors = []
        page.on("pageerror", lambda e:errors.append(str(e)))
        page.goto((project/"scene.html").as_uri(), wait_until="load")
        page.evaluate("document.fonts.ready")
        page.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        samples = [page.evaluate("t=>renderAt(t)", t) for t in (0,data["duration"]/4,data["duration"]/2,data["duration"])]
        page.evaluate("t=>renderAt(t)", at)
        before = page.locator("#stage").evaluate("e=>e.outerHTML")
        page.evaluate("renderAt(0)")
        page.evaluate("t=>renderAt(t)", at)
        repeat = page.locator("#stage").evaluate("e=>e.outerHTML") == before
        # The scene is self-contained and may predate an edit to the project's data.json.
        embedded = json.loads(page.evaluate("JSON.stringify(window.VIDEO_DATA)"))
        details = page.evaluate((SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8"),
                                {"pool":pooled_summary(data), "palette":chart_palette(data),
                                 "selection":palette_decision(data)})
        motion = page.evaluate((SKILL/"scripts/video_chart_motion_audit.js").read_text(encoding="utf-8"),data["duration"])
        page.evaluate("t=>renderAt(t)", at)
        comparisons = None if data.get("kind") == "time-series" else data["records"]
        rows = data["observations"] if comparisons is None else comparisons
        checks = {"labelsWithinFrame":not details["outside"],"pairwiseLabelClearance":not details["overlaps"],"unitsVisible":details["unitsVisible"],
                  "labelsClearOfMarks":not details["markOverlaps"],
                  "titleMatchesSource":details["titleMatchesSource"],
                  "localizedLabels":details["localizedLabels"],
                  "readableType":details["minFontPx"] >= 12,"visibleNumbers":details["visibleNumbers"],
                  "sourceMatchesScene":embedded == data, "sourceLabels":details["sourceLabels"],
                  "sourceValues":details["values"] == [r["value"] for r in rows],
                  "signedMarksAndGaps":details["validMarks"],"solidPaint":details["solidPaint"],
                  "paletteMatchesScene":details["paletteMatchesScene"],
                  "repeatSeek":repeat,"noBrowserErrors":not errors,"realD3":page.evaluate("d3.version")=="7.9.0"}
        checks["sharedValueScale" if comparisons is None else "sameZeroBasedScale"] = details["scale"]
        if comparisons is None:
            if "threshold" in data:
                checks["thresholdMatchesScale"] = details["thresholdMatchesScale"]
            if "timeUnit" in data:
                checks["numericTimeSpacing"] = details["numericTimeSpacing"]
                checks["timeUnitVisible"] = details["timeUnitVisible"]
            else:
                checks["calendarSpacing"] = details["calendarSpacing"]
        if motion["supported"]:
            checks["focusAndMotion"] = motion["ok"]
        report = {"ok":all(checks.values()),"checks":checks,"sourceValues":rows,"unit":data["unit"],
                  "locale":data.get("locale","en"),"duration":data["duration"],"fps":a.fps,"frameCount":expected_frames,
                  "palette":palette_decision(data)["selected"],"paletteDecision":palette_decision(data),
                  "d3Version":page.evaluate("d3.version"),"samples":samples,
                  "viewport":[a.width,a.height],"seconds":at,"motion":motion,"details":details,"errors":errors}
        # Keep source attribution in the receipt, independent of the visible captions.
        for key in ("source", "sources", "focusCues"):
            if key in data:
                report[key] = data[key]
        if not checks["sourceMatchesScene"]:
            report["sourceMismatch"] = ("Run update --project with the edited data.json for a stock scene, "
                                        "or build it in a new directory.")
        for path in (a.screenshot,a.svg,a.receipt):
            path.resolve().parent.mkdir(parents=True,exist_ok=True)
        page.screenshot(path=str(a.screenshot.resolve()))
        svg = page.locator("#stage").evaluate("""e=>{const c=e.cloneNode(true),v=c.viewBox.baseVal;
            c.setAttribute('width',v.width);c.setAttribute('height',v.height);
            c.setAttribute('font-family','ChartSpace, Arial, sans-serif');return new XMLSerializer().serializeToString(c)}""")
        a.svg.write_text(svg,encoding="utf-8")
        if report["ok"] and a.mp4:
            report["movie"] = export_movie(page, a.mp4, data["duration"], a.fps, standard=standard)
            with a.mp4.open("rb") as stream:
                report["output_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        a.receipt.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        browser.close()
    print(json.dumps({"ok":report["ok"],"checks":checks}))
    return 0 if report["ok"] else 2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("build","update","export"))
    p.add_argument("--project",type=Path,required=True)
    p.add_argument("--colorset", choices=("auto", *COLORSETS), help="Auto by default. Override the JSON at build time.")
    for key in ("data","svg","screenshot","receipt"):
        p.add_argument("--"+key,type=Path)
    p.add_argument("--width",type=int,default=1920)
    p.add_argument("--height",type=int,default=1080)
    p.add_argument("--at",type=float,help="Frame time in seconds; default is the end.")
    p.add_argument("--mp4",type=Path,help="Also render the whole chart to silent H.264 using FFmpeg.")
    p.add_argument("--fps",type=int,default=24,help="Export frame rate, 1–60 fps (default 24).")
    a=p.parse_args()
    project=a.project.resolve()
    if project.is_relative_to(SKILL):
        p.error("Keep generated files outside the skill.")
    if a.command in ("build","update"):
        report = {"ok":True,"project":str(project)}
        if a.command == "update":
            if any((a.data,a.colorset,a.mp4,a.svg,a.screenshot,a.receipt)):
                p.error("update reads the project's data.json. Run export separately for new output files.")
            try:
                data, report["sceneChanged"] = update_project(project)
            except (OSError, ValueError) as exc:
                p.error(str(exc))
        else:
            if not a.data:
                p.error("--data is required for build.")
            data=json.loads(a.data.read_text(encoding="utf-8-sig"))
            if a.colorset and isinstance(data,dict):
                data["colorset"] = a.colorset
            check_data(data)
            build_project(project,data)
        choice=palette_decision(data)
        report.update(duration=data["duration"],palette=choice["selected"],paletteDecision=choice)
        print(json.dumps(report))
        return 0
    if a.colorset:
        p.error("Choose --colorset at build time. Export uses the embedded colorset.")
    if not all((a.svg,a.screenshot,a.receipt)):
        p.error("export requires --svg, --screenshot and --receipt.")
    if importlib.util.find_spec("playwright") is None:
        runner=shutil.which("uv")
        if not runner:
            p.error("Use uv run --script to resolve Playwright.")
        return subprocess.call([runner,"run","--script",str(Path(__file__).resolve()),*sys.argv[1:]])
    data=check_data(json.loads((project/"data.json").read_text(encoding="utf-8-sig")))
    return export(a,project,data)


if __name__=="__main__":
    raise SystemExit(main())
