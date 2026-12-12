#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=10,<13"]
# ///
"""Check the bundled gallery offline, or rebuild it from verified kit movies."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile


ASSETS = Path(__file__).resolve().parents[1] / "assets"
# Adjacent examples answer related questions. New kits follow in name order.
ORDER = ("entradas", "evento", "flujo", "carga", "mejora", "tasas", "conjunto",
         "tendencia", "jerarquia", "grupos", "mensajes", "estados", "rango", "trayectoria")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def kits(assets):
    paths = {p.stem: p for p in sorted((assets / "kits").glob("*.json"))}
    if not paths:
        raise ValueError("No kits found.")
    return [paths[name] for name in dict.fromkeys((*ORDER, *paths)) if name in paths]


def fingerprint(path):
    # Preserve source column order. Ignore line endings and indentation.
    return hashlib.sha256(json.dumps(read(path), allow_nan=False).encode()).hexdigest()


def check(assets, out):
    manifest = read(out / "kit-gallery.json")
    if manifest["image_sha256"] != hashlib.sha256((out / "kit-gallery.jpg").read_bytes()).hexdigest():
        raise ValueError("Gallery image differs from its receipt.")
    current = {p.stem: fingerprint(p) for p in kits(assets)}
    saved = {name: item["brief_sha256"] for name, item in manifest["kits"].items()}
    stale = sorted(key for key in current.keys() | saved.keys() if current.get(key) != saved.get(key))
    if stale or list(saved) != list(current):
        raise ValueError("Rebuild the gallery for " + (", ".join(stale) or "the new reading order"))
    return len(current)


def final_frame(brief, folder, engines):
    from PIL import Image
    from brief_film import prepare
    from line_world import from_brief, verify_delivery

    shot = prepare(brief, engines)
    recipe, direction, chart = shot["recipe"], shot["notes"], shot["chart"]
    expected = direction["d3_chart"].copy() if chart else recipe or direction["static_scene"]
    if expected.get("kind") == "time-series":
        expected.setdefault("revealObservations", True)
    if not folder.exists():
        from_brief(brief, folder, prepared=(recipe, direction))
    source = folder / ("data.json" if chart else "scene.json")
    if not source.is_file() or read(source) != expected:
        raise ValueError(f"Use a fresh render for {brief.name}. Check {folder}.")
    movie_hash = verify_delivery(folder, chart=chart, direction=direction)
    qa = read(folder / "scene.qa.json")
    clock = qa["movie"] if chart else qa
    if clock["fps"] != direction["format"]["fps"] or clock["frames"] != shot["frames"]:
        raise ValueError(f"Frame clock differs from the plan for {brief.name}.")
    index = clock["frames"] - 1
    # Decode the final source frame, never the separate preview or poster.
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
               "-i", str(folder / "scene.mp4"),
               "-vf", f"select=eq(n\\,{index}),scale=512:288:flags=lanczos", "-frames:v", "1",
               "-f", "image2pipe", "-c:v", "png", "-"]
    data = subprocess.check_output(command)
    with Image.open(io.BytesIO(data)) as image:
        return image.convert("RGB"), {"brief_sha256": fingerprint(brief), "movie_sha256": movie_hash,
                                      "frame": index, "fps": clock["fps"]}


def rebuild(assets, out, renders):
    from PIL import Image, ImageDraw, ImageFont
    paths = kits(assets)
    ink, red, muted = "#1c1c1c", "#9e1b32", "#696969"
    width, height, gap = 512, 354, 16
    rows = (len(paths) + 3) // 3
    sheet = Image.new("RGB", (3 * (width + gap) + gap, rows * (height + gap) + gap), "#e7e7e7")
    draw = ImageDraw.Draw(sheet)
    def font(size):
        return ImageFont.truetype(str(assets / "fonts/space-grotesk.ttf"), size)

    draw.rectangle((gap, gap, gap + width - 1, gap + height - 1), fill="white")
    draw.ellipse((48, 64, 66, 82), fill=red)
    draw.text((80, 73), "LINE WORLD", font=font(21), anchor="lm", fill=ink)
    draw.text((48, 148), "Atlas de planos", font=font(52), anchor="lm", fill=ink)
    draw.text((48, 204), f"{len(paths)} ejemplos con datos ficticios", font=font(24), anchor="lm", fill=red)
    draw.text((48, 282), "Cada imagen muestra el fotograma final.", font=font(19), anchor="lm", fill=muted)
    draw.text((48, 312), "Copia el JSON de assets/kits/ a tu proyecto.", font=font(19), anchor="lm", fill=muted)
    records, engines = {}, {}
    for i, path in enumerate(paths, 1):
        frame, record = final_frame(path, renders / path.stem, engines)
        records[path.stem] = record
        x = gap + (i % 3) * (width + gap)
        y = gap + (i // 3) * (height + gap)
        draw.rectangle((x, y, x + width - 1, y + height - 1), fill="white")
        sheet.paste(frame, (x, y))
        draw.text((x + 16, y + 302), path.name, font=font(20), anchor="lm", fill=red)
        seconds = (record["frame"] + 1) / record["fps"]
        draw.text((x + width - 16, y + 302), f"{seconds:.2f} s".replace(".", ","),
                  font=font(16), anchor="rm", fill=muted)
        question = read(path)["brief"]
        face = next((f for f in map(font, range(17, 12, -1)) if f.getlength(question) <= width - 32), None)
        if not face:
            raise ValueError(f"Shorten the gallery question in {path.name}.")
        draw.text((x + 16, y + 332), question, font=face, anchor="lm", fill=ink)
    encoded = io.BytesIO()
    sheet.save(encoded, "JPEG", quality=81, optimize=True, subsampling=1)
    data = encoded.getvalue()
    manifest = {"image_sha256": hashlib.sha256(data).hexdigest(), "kits": records}
    out.mkdir(parents=True, exist_ok=True)
    (out / "kit-gallery.jpg").write_bytes(data)
    (out / "kit-gallery.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Regenerate the image and receipt with Pillow and FFmpeg.")
    parser.add_argument("--renders", type=Path, help="Reuse verified from-brief outputs under <folder>/<kit-id>/.")
    parser.add_argument("--out", type=Path, default=ASSETS, help="Gallery directory. Defaults to the plugin assets.")
    args = parser.parse_args()
    if args.renders and not args.rebuild:
        parser.error("--renders requires --rebuild.")
    try:
        if args.rebuild:
            with tempfile.TemporaryDirectory() as tmp:
                rebuild(ASSETS, args.out, args.renders or Path(tmp))
        print(f"{check(ASSETS, args.out)} kits · {args.out / 'kit-gallery.jpg'}")
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
