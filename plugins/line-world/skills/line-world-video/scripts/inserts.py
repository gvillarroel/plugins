#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "Pillow>=11,<13"]
# ///
"""Preview, customize and pre-render transparent Line World video inserts."""
import argparse
import base64
from contextlib import contextmanager
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
CATALOG = ASSETS / "inserts/catalog.json"


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def load(path):
    if path.stat().st_size > 128_000:
        raise ValueError("Use a compact insert JSON under 128 KB.")
    obj = json.loads(path.read_text("utf-8-sig"))
    dump(obj)  # Reject non-finite JSON numbers before crossing a JS boundary.
    return obj


def items(source=None):
    catalog = load(CATALOG)
    if source is None:
        return catalog
    if source in {row["id"] for row in catalog}:
        return [row for row in catalog if row["id"] == source]
    path = Path(source)
    paths = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not 1 <= len(paths) <= 50:
        raise ValueError("Provide one to fifty editable .json files.")
    titles = {row["spec"]["kind"]: row["title"] for row in catalog}
    result = []
    for filename in paths:
        spec = load(filename)
        if not isinstance(spec, dict) or not isinstance(spec.get("kind"), str) or spec["kind"] not in titles:
            raise ValueError(f"Unknown insert kind in {filename}.")
        # Browsers append a counter to the name when downloading a second edit.
        key = re.sub(r" \((\d+)\)$", r"-\1", filename.stem).replace(" ", "_")
        if (not re.fullmatch(r"[\w-]{1,80}", key) or key.casefold() in {r["id"].casefold() for r in result}
                or re.fullmatch(r"(?:con|prn|aux|nul|com\d|lpt\d)", key, re.I)):
            raise ValueError(f"Choose unique file names using letters, digits, '-' and '_': {key}")
        title = titles[spec["kind"]]
        if len(paths) > 1:
            title += " · " + key.replace("_", " ")
        result.append(dict(id=key, title=title, spec=spec))
    return result


def engine():
    return "\n".join((ASSETS / "runtime" / name).read_text("utf-8")
                     for name in ("insert-icons.js", "video-inserts.js"))


def font():
    directory = ASSETS / "fonts"
    data = base64.b64encode((directory / "space-grotesk.ttf").read_bytes()).decode("ascii")
    license_text = (directory / "OFL.txt").read_text("utf-8")
    return (f"/*{license_text}*/\n@font-face{{font-family:'Space Grotesk';font-weight:300 700;"
            f"src:url(data:font/ttf;base64,{data}) format('truetype')}}")


def gallery(rows):
    html = (ASSETS / "templates/insert-gallery.html").read_text("utf-8")
    sample = base64.b64encode((ASSETS / "inserts/warehouse.jpg").read_bytes()).decode("ascii")
    for token, value in (("__FONT_CSS__", font()), ("__SAMPLE__", "data:image/jpeg;base64," + sample),
                         ("__INSERT_ENGINE__", engine()),
                         ("__INSERT_ITEMS__", dump(rows).replace("<", "\\u003c"))):
        if html.count(token) != 1:
            raise ValueError("Missing or duplicate gallery slot " + token)
        html = html.replace(token, value)
    return html


def unused(path, suffix=None):
    if suffix and path.suffix.lower() != suffix:
        raise ValueError("Use a new " + suffix + " file.")
    if path.resolve().is_relative_to(ROOT) or path.exists() or path.is_symlink():
        raise ValueError(f"Choose an unused path outside the plugin: {path}")
    path.parent.mkdir(exist_ok=True, parents=True)


def write(path, content):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(content)


@contextmanager
def session():
    from playwright.sync_api import Error, sync_playwright
    from inspect_focus import browser_path

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=browser_path(), headless=True)
            try:
                page = browser.new_page(offline=True)
                page.add_style_tag(content=font())
                page.add_script_tag(content=engine())
                page.evaluate("""async () => {
                    const fonts = await document.fonts.load('600 40px "Space Grotesk"');
                    if (!fonts.length) throw Error('Missing Space Grotesk');
                    await document.fonts.ready;
                }""")
                yield page
            finally:
                browser.close()
        except Error as exc:
            raise ValueError(str(exc)) from exc


def brief_fade(duration, fps):
    """Leave the first and last frames clear around a stable reading pose."""
    frames = math.ceil(Fraction(str(duration)) * fps)
    if frames < 3:
        raise ValueError("Use a transparent PNG with --until for a cut shorter than three frames.")
    ramp = max(1, round(min(frames, fps) * Fraction(3, 20)))
    return [float(i / fps) for i in (ramp, frames-1-ramp, frames-1)]


def prepare(page, spec, width, height, *, fade=None):
    return page.evaluate("""([spec,w,h,fade]) => {
        const canvas = window.insertCanvas = document.createElement('canvas');
        canvas.width=w; canvas.height=h;
        const p = window.insertPlayer = LineWorldInserts.create(canvas,fade ? {...spec,duration:3.5} : spec);
        if (!fade) return {plate_bounds:p.bounds, hold_s:p.hold};
        // A short clip needs the complete figure immediately. Fade the entire
        // settled canvas as a unit so overlapping objects keep their contrast.
        const [up,down,last]=fade, ctx=canvas.getContext("2d");
        const hold=[up,down];
        window.insertPlayer={hold, draw(t) {
            if (t<=0 || t>=last) return p.draw(0);
            p.draw(p.hold[0]);
            if (t>=up && t<=down) return;
            const q=t<up ? t/up : (last-t)/(last-down);
            ctx.save();
            ctx.globalCompositeOperation="destination-in";
            ctx.globalAlpha=q*q*(3-2*q);
            ctx.fillRect(0,0,w,h);
            ctx.restore();
        }};
        return {plate_bounds:p.bounds, hold_s:hold, motion:"short_fade"};
    }""", [spec, width, height, fade])


def render_settings(size=None, fps=None, portrait=False, match_video=None):
    if match_video is not None:
        from compose_insert import inspect

        if size is not None or fps is not None or portrait:
            raise ValueError("--match-video sets the exact dimensions and fps. Omit --size, --fps and --portrait.")
        base, _, rate, _ = inspect(match_video.resolve(strict=True), source=True)
        return base["width"], base["height"], rate
    size = size or 1080
    width, height = size * 16 // 9, size
    if portrait:
        width, height = height, width
    return width, height, fps or 24


def produce(page, row, targets, *, width, height, fps, fade=None):
    from insert_export import export

    spec = row["spec"]
    layout = prepare(page, spec, width, height, fade=fade)
    reports = []
    for path in targets:
        result = export(page, path, width=width, height=height, fps=fps, duration=spec["duration"])
        reports.append(dict(id=row["id"], file=path.name, **layout, **result))
    return reports


def sheet(page, rows, dest):
    """Render the actual reading poses at a common scale for typography review."""
    encoded = page.evaluate("""rows => {
        const board=document.createElement('canvas'), frame=document.createElement('canvas');
        frame.width=1600; frame.height=900;
        board.width=rows.length===1?860:1720;
        board.height=Math.ceil(rows.length/2)*460;
        const ctx=board.getContext('2d');
        ctx.fillStyle='#e8ecef';
        ctx.fillRect(0,0,board.width,board.height);
        rows.forEach(({id,spec},i)=>{
            const player=LineWorldInserts.create(frame,spec);
            const [x,y,w,h]=player.previewBounds;
            const scale=Math.min(1,780/(w*1600),350/(h*900));
            const left=i%2*860, top=Math.floor(i/2)*460;
            ctx.fillStyle='#333e48';
            ctx.font='600 24px "Space Grotesk"';
            ctx.textAlign='left';
            ctx.fillText(id,left+40,top+43,610);
            ctx.textAlign='right';
            ctx.fillText(spec.duration+' s',left+820,top+43);
            ctx.fillStyle='#cbd3d9';
            ctx.fillRect(left+40,top+60,780,1);
            ctx.drawImage(frame,x*1600,y*900,w*1600,h*900,
                left+430-w*800*scale,top+254-h*450*scale,w*1600*scale,h*900*scale);
        });
        return board.toDataURL('image/png').split(',')[1];
    }""", rows)
    with dest.open("xb") as stream:
        stream.write(base64.b64decode(encoded, validate=True))


def pack(page, rows, dest, size, fps, formats, *, match_video=None):
    unused(dest)
    if match_video is not None:
        if list(formats) != [False]:
            raise ValueError("Use --match-video without --portrait or --both.")
        layouts = [("original", *render_settings(size, fps, match_video=match_video))]
    else:
        layouts = [("vertical" if portrait else "horizontal", *render_settings(size, fps, portrait))
                   for portrait in formats]
    with tempfile.TemporaryDirectory(prefix=".inserts-", dir=dest.parent) as tmp:
        project = Path(tmp) / "output"
        specs = project / "datos"
        specs.mkdir(parents=True)
        write(project / "galeria.html", gallery(rows))
        sheet(page, rows, project / "catalogo.png")
        icons = project / "iconos"
        icons.mkdir()
        for name, svg in page.evaluate("() => LineWorldInsertIcons.names.map(id => [id, LineWorldInsertIcons.svg(id)])"):
            write(icons / (name + ".svg"), svg)
        manifest = {"files": [], "renderer_sha256": hashlib.sha256((font()+engine()).encode()).hexdigest()}
        for row in rows:
            write(specs / (row["id"] + ".json"), dump(row["spec"]))
        for name, width, height, rate in layouts:
            folder = project / name
            folder.mkdir()
            plan, cursor = [], 0
            for row in rows:
                files = [folder / (row["id"] + suffix) for suffix in (".mov", ".png")]
                for report in produce(page, row, files, width=width, height=height, fps=rate):
                    report["file"] = folder.name + "/" + report["file"]
                    manifest["files"].append(report)
                    if report["codec"] == "qtrle":
                        if match_video is not None:
                            start = f"{cursor}f"
                        else:
                            start = cursor // rate if cursor % rate == 0 else f"{cursor}/{rate}"
                        plan.append({"insert": report["file"], "at": start})
                        cursor += report["frames"] + math.ceil(rate / 2)
            write(project / f"plan-{folder.name}.json", dump(plan))
        write(project / "manifest.json", dump(manifest))
        unused(dest)
        project.rename(dest)
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("list", help="List available templates")
    init = commands.add_parser("init", help="Copy one editable template")
    init.add_argument("template", choices=[row["id"] for row in items()])
    preview = commands.add_parser("gallery", help="Build an offline HTML editor")
    contact = commands.add_parser("sheet", help="Compare cropped reading poses in a PNG")
    render = commands.add_parser("render", help="Export one transparent PNG or MOV")
    render.add_argument("source", help="Template id or path to an edited .json")
    render.add_argument("--report", type=Path)
    render.add_argument("--duration", type=float, help="MOV seconds, up to 60. Under 3.5 s, fade a settled pose.")
    render.add_argument("--position", choices=("top-left", "top-right", "bottom-left", "bottom-right"),
                        help="Choose a corner for this export without modifying the template.")
    render.add_argument("--caption-safe", action="store_true", help="Leave the bottom 24%% clear for subtitles.")
    render.add_argument("--reel-safe", action="store_true", help="Leave the rightmost 15%% clear for Reel controls.")
    batch = commands.add_parser("pack", help="Build a reusable directory of MOV and PNG inserts")
    batch.add_argument("--project", type=Path, required=True)
    for cmd in (init, preview, contact, render):
        cmd.add_argument("--output", type=Path, required=True)
    for cmd in (preview, contact, batch):
        cmd.add_argument("--input", help="Optional id, .json or directory of editable files")
    for cmd in (batch, render):
        cmd.add_argument("--size", type=int, choices=(720, 1080, 2160), help="Short edge in pixels (default 1080)")
        cmd.add_argument("--fps", type=int, choices=(24, 25, 30, 50, 60), help="Frame rate (default 24)")
        group = cmd.add_mutually_exclusive_group()
        group.add_argument("--portrait", action="store_true")
        group.add_argument("--match-video", type=Path,
                           help="Use the canvas and exact frame rate of a local CFR MP4/MOV.")
        if cmd is batch:
            group.add_argument("--both", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            for row in items():
                print(row["id"], row["spec"]["duration"], row["title"], sep="\t")
        elif args.command == "init":
            unused(args.output, ".json")
            write(args.output, dump(items(args.template)[0]["spec"]))
        elif args.command == "gallery":
            unused(args.output, ".html")
            write(args.output, gallery(items(args.input)))
        elif args.command == "sheet":
            unused(args.output, ".png")
            rows = items(args.input)
            with session() as page:
                sheet(page, rows, args.output)
        elif args.command == "render":
            unused(args.output)
            rows = items(args.source)
            if len(rows) != 1 or args.output.suffix.lower() not in (".mov", ".png"):
                raise ValueError("Use one template and a .mov or .png output.")
            if args.report:
                unused(args.report, ".json")
            width, height, fps = render_settings(args.size, args.fps, args.portrait, args.match_video)
            spec = rows[0]["spec"]
            fade = None
            if args.duration is not None:
                if args.output.suffix.lower() != ".mov":
                    raise ValueError("Set the end of a static PNG with compose_insert.py --until.")
                if not 0 < args.duration <= 60:
                    raise ValueError("Use a positive MOV duration of at most 60 seconds.")
                if args.duration < 3.5:
                    fade = brief_fade(args.duration, fps)
                spec["duration"] = args.duration
            if spec["kind"] == "callout" and (args.caption_safe or args.reel_safe or args.position):
                raise ValueError("Set the callout target directly. Its position follows the object in the shot.")
            if args.position:
                spec["position"] = args.position
            if args.caption_safe:
                spec["captionSafe"] = True
            if args.reel_safe:
                spec["reelSafe"] = True
            with session() as page:
                report, = produce(page, rows[0], [args.output], width=width, height=height, fps=fps, fade=fade)
            if args.report:
                write(args.report, dump(report))
            print(dump({k: v for k, v in report.items() if k != "verification"}))
        else:
            unused(args.project)
            rows = items(args.input)
            with session() as page:
                manifest = pack(page, rows, args.project, args.size, args.fps,
                                [False, True] if args.both else [args.portrait], match_video=args.match_video)
            print(f"{len(manifest['files'])} verified files in {args.project}")
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
