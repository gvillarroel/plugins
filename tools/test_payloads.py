#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow==12.2.0"]
# ///
"""Exercise installed-layout workflows from a separate workspace, without remote services."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from sync_slidev import SKILLS, synchronize

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"


def verify_slidev(work):
    if problems := synchronize(SKILLS):
        raise ValueError("\n".join(problems))

    skills = work / "skills"
    for name in ("slidev-animejs", "slidev-echarts"):
        shutil.copytree(SKILLS / name, skills / name)
    source, target = skills / "slidev-animejs", skills / "slidev-echarts"
    missing = Path("scripts/check_mermaid_deck.py")
    changed = Path("assets/templates/slidev-layouts/lib/slidev-layouts.mjs")
    obsolete = changed.with_name("former-layout.mjs")
    custom = Path("scripts/capture_deck.py")
    (target / missing).unlink()
    (target / changed).write_bytes(b"diverged")
    (target / obsolete).write_bytes(b"review before removal")
    (target / custom).write_bytes(b"skill-specific version")

    # Exercise an alternate spelling of the temporary workspace, as on Windows.
    problems = synchronize(skills / "slidev-animejs" / "..")
    for path in (missing, changed, obsolete):
        if not any(path.as_posix() in problem for problem in problems):
            raise ValueError(f"Slidev check missed {path}")
    if (target / missing).exists() or (target / changed).read_bytes() != b"diverged":
        raise ValueError("Slidev check modified its input")
    remaining = synchronize(skills, write=True)
    if len(remaining) != 1 or obsolete.as_posix() not in remaining[0]:
        raise ValueError(f"Expected one file for manual review: {remaining}")
    for path, content in [(obsolete, b"review before removal"), (custom, b"skill-specific version")]:
        if (target / path).read_bytes() != content:
            raise ValueError(f"Slidev sync changed {path}, which has no shared source")
    for path in (missing, changed):
        if (target / path).read_bytes() != (source / path).read_bytes():
            raise ValueError(f"Slidev sync failed to restore {path}")


def check_public_skill_menus(run):
    expected = {
        "plugin-authoring": {
            "chatgpt-desktop-plugin-ui", "code-native-plugin-ui", "codex-plugin-ui",
            "desktop-chat-plugin-ui", "desktop-plugin-ui", "gemini-enterprise-ui",
            "pi-extension-ui",
        },
        "knowledge-catalog-reader": {
            "catalog-open", "catalog-project", "catalog-view", "consume-catalog-domain",
        },
        "semantic-curation": {
            "domains-open", "domains-project", "domains-view",
            "knowledge-catalog-curator", "knowledge-catalog-domains",
            "kc-discover-assets", "kc-curate-context", "kc-curate-semantic-model",
            "kc-extract-ontologies", "kc-extract-with-ontology",
        },
    }
    inspector = "plugin-authoring/skills/desktop-plugin-ui/scripts/check_skill_surface.py"
    for plugin, public_skills in expected.items():
        run(inspector, str(PLUGINS / plugin), "--expect", *sorted(public_skills))


def main():
    with tempfile.TemporaryDirectory(prefix="plugin-work-") as temporary:
        work = Path(temporary)
        verify_slidev(work)

        def run(script, *args):
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(PLUGINS / script), *args],
                cwd=work, encoding="utf-8", errors="replace", capture_output=True, timeout=90,
            )
            if result.returncode:
                raise RuntimeError(f"{script}\n{result.stdout}\n{result.stderr}")
            return result.stdout

        check_public_skill_menus(run)
        inspect = json.loads(run("semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py",
                                 "inspect"))
        if not inspect["valid"]:
            raise ValueError("Curator rejected its embedded runtime")
        evidence = json.loads(run(
            "knowledge-authoring/skills/review-knowledge-methodology/scripts/query_expert_knowledge.py",
            "verify",
        ))
        if evidence["status"] != "pass" or not evidence["record_count"]:
            raise ValueError("Knowledge verification failed")

        wiki = PLUGINS / "knowledge-tools/skills/openwiki-knowledge"
        for module, digest in json.loads((wiki / "runtime-manifest.json").read_bytes())["modules"].items():
            if hashlib.sha256((wiki / "assets/runtime/knowledge" / module).read_bytes()).hexdigest() != digest:
                raise ValueError(f"OpenWiki runtime mismatch: {module}")
        for suite in ("plugin-authoring/skills/desktop-plugin-ui/scripts/test_check_skill_surface.py",
                      "plugin-authoring/skills/desktop-plugin-ui/scripts/test_check_mcp_view.py",
                      "editorial-research/skills/choose-contextual-gif/scripts/test_download_gif.py",
                      "editorial-research/skills/choose-contextual-gif/scripts/test_select_gif.py",
                      "store-studio/skills/product-design-critic/scripts/test_review_evidence.py"):
            run(suite)

        Image.new("RGB", (80, 80), "white").save(work / "reference.png")
        Image.new("RGBA", (30, 30), "red").save(work / "art.png")
        run("store-studio/skills/create-printify-product/scripts/build_reference_preview.py",
            "--reference-image", "reference.png", "--art", "art.png", "--box", "0.25,0.25,0.5,0.5",
            "--opacity", "1", "--output", "result/preview.png")
        with Image.open(work / "result/preview.png") as preview:
            if preview.convert("RGB").getpixel((40, 40)) != (255, 0, 0):
                raise ValueError("Artwork is missing from the preview")
    print("Slidev scaffolding, plugin authoring checks, Curator, expert corpus, OpenWiki, GIF selection/download, review evidence and print preview passed.")


if __name__ == "__main__":
    main()
