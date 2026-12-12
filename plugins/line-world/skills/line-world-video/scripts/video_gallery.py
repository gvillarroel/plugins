#!/usr/bin/env python3
"""Build a portable local catalogue from the same verified films users can edit."""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import tempfile

from brief_film import KITS, SKILL, film, outside_plugin, read
from video_examples import ENTRIES, example_kind, example_request


ASSETS = SKILL / "assets"
FILMS = ASSETS / "examples" / "films"


def example(key):
    if key not in ENTRIES:
        raise ValueError("Choose a gallery ID from " + ", ".join(ENTRIES))
    path = FILMS / (key + ".json")
    if path.is_file():
        return read(path)
    return {"shots":[read(KITS / (key + ".json"))]}


def inventory():
    available = {p.stem for root in (KITS,FILMS) for p in root.glob("*.json")}
    delta = available.symmetric_difference(ENTRIES)
    if delta:
        raise ValueError("Check the gallery entries for " + ", ".join(sorted(delta)))
    return list(ENTRIES)


def select(keys):
    names = inventory()
    if keys is None:
        return names
    if not keys or len(set(keys))!=len(keys) or set(keys)-set(names):
        raise ValueError("Choose distinct examples from " + ", ".join(names))
    return keys


def start_example(project, key):
    """Create the same editable file as the download, without rendering a gallery."""
    outside_plugin(project)
    manifest = example(key)
    if project.exists() and (not project.is_dir() or any(project.iterdir())):
        raise ValueError("Choose an empty project to protect existing edits.")
    project.mkdir(parents=True, exist_ok=True)
    path = project / "film.json"
    with path.open("x",encoding="utf-8",newline="\n") as stream:
        json.dump(manifest,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write("\n")
    return dict(manifest=str(path),example=key,data=example_kind(key))


def build_record(key, root):
    group, title, note, kind = ENTRIES[key]
    manifest = example(key)
    project = root / key
    body = json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    digest = hashlib.sha256(body.encode()).hexdigest()
    path = project / ("example-" + digest[:20] + ".json")
    project.mkdir(parents=True,exist_ok=True)
    try:
        with path.open("x",encoding="utf-8",newline="\n") as stream:
            stream.write(body)
    except FileExistsError:
        pass
    if path.is_symlink() or read(path)!=manifest:
        raise ValueError(f"Edited example in {project}. Keep your copy and choose another project.")
    result = film(path,project)
    data = Path(result["movie"]).read_bytes()
    if hashlib.sha256(data).hexdigest()!=result["output_sha256"] or result["audio"]:
        raise ValueError(f"Unexpected gallery media for {key}.")
    return dict(id=key,group=group,title=title,description=note,kind=kind,
                synthetic=example_kind(key)=="illustrative",source=body,request=example_request(key),
                width=result["width"],height=result["height"],fps=result["fps"],frames=result["frames"],
                sha256=result["output_sha256"],size=len(data),payload=base64.b64encode(data).decode("ascii"))


def build_gallery(project, output, keys=None):
    names = select(keys)
    outside_plugin(project)
    outside_plugin(output)
    if output.suffix.lower()!=".html" or output.exists() or output.is_symlink():
        raise ValueError("Choose an unused .html destination outside the plugin.")
    template = (ASSETS/"templates/video-gallery.html").read_text(encoding="utf-8")
    font = (ASSETS/"fonts/space-grotesk.ttf").read_bytes()
    license_text = (ASSETS/"fonts/OFL.txt").read_text(encoding="utf-8")
    template = template.replace("__FONT__",base64.b64encode(font).decode("ascii"))
    template = template.replace("__FONT_LICENSE__",html.escape(license_text))
    start, end = template.split("__RECORDS__")
    output.parent.mkdir(parents=True,exist_ok=True)
    # Stream one record at a time. Embedded MP4s are the verified originals.
    with tempfile.TemporaryDirectory(dir=output.parent,prefix=".gallery-") as temp:
        candidate = Path(temp) / "gallery.html"
        with candidate.open("w",encoding="utf-8",newline="\n") as doc:
            doc.write(start)
            doc.write("[")
            for i,name in enumerate(names):
                if i:
                    doc.write(",")
                if not (project/name).resolve().is_relative_to(project.resolve()):
                    raise ValueError("Keep each example inside the gallery project.")
                record = build_record(name,project)
                doc.write(json.dumps(record,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c"))
            doc.write("]")
            doc.write(end)
        if os.name=="nt":
            candidate.rename(output)
        else:
            os.link(candidate,output)
    with output.open("rb") as stream:
        checksum = hashlib.file_digest(stream,"sha256").hexdigest()
    return dict(file=str(output),examples=names,bytes=output.stat().st_size,sha256=checksum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list",action="store_true",help="List the available IDs without rendering.")
    parser.add_argument("--project",type=Path,help="Work directory for reusable verified shots.")
    parser.add_argument("--output",type=Path,help="Unused standalone HTML file.")
    parser.add_argument("--only",nargs="+",help="Example IDs, in the desired order. Defaults to the whole catalogue.")
    args = parser.parse_args()
    try:
        if args.list:
            result = {key:ENTRIES[key][1] for key in select(args.only)}
        else:
            if not args.project or not args.output:
                parser.error("Supply --project and --output or use --list.")
            result = build_gallery(args.project.resolve(),args.output.absolute(),args.only)
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,OSError,KeyError) as exc:
        parser.exit(2,str(exc)+"\n")


if __name__ == "__main__":
    main()
