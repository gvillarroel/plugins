#!/usr/bin/env python3
"""Check or refresh the standalone ECharts copy of the shared Slidev scaffolding."""

import argparse
import shutil
import sys
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "plugins/presentation-studio/skills"
TEMPLATE_TREES = (
    "slidev-diagram-style",
    "slidev-hyperframes",
    "slidev-hyperframes-starter",
    "slidev-layouts",
)
SHARED_SCRIPTS = (
    "check_hyperframes_deck.py",
    "check_layout_deck.py",
    "check_mermaid_deck.py",
    "scaffold_hyperframes_deck.py",
)


def template_files(root, tree):
    return {p.relative_to(root) for p in (root / tree).rglob("*") if p.is_file()}


def synchronize(skills, write=False):
    # Canonicalize the workspace before checking that each template is standalone.
    if skills.is_symlink():
        raise ValueError(f"Expected a standalone skills directory at {skills}")
    skills = skills.resolve(strict=True)
    source = skills / "slidev-animejs"
    target = skills / "slidev-echarts"
    expected = {Path("scripts") / name for name in SHARED_SCRIPTS}
    extra = set()
    for name in TEMPLATE_TREES:
        tree = Path("assets/templates") / name
        files = template_files(source, tree)
        if not files:
            raise ValueError(f"Empty or missing source template tree: {source / tree}")
        expected.update(files)
        extra.update(template_files(target, tree) - files)

    messages = [f"Only in slidev-echarts (review manually): {p.as_posix()}" for p in sorted(extra)]
    for relative in sorted(expected):
        original, copy = source / relative, target / relative
        if original.resolve() != original or copy.resolve() != copy:
            raise ValueError(f"Expected standalone files at {relative.as_posix()}")
        if copy.exists() and not copy.is_file():
            raise ValueError(f"Expected a file at {copy}")
        content = original.read_bytes()
        if copy.is_file() and content == copy.read_bytes():
            continue
        if write:
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, copy)
        else:
            status = "Changed" if copy.exists() else "Missing"
            messages.append(f"{status} in slidev-echarts: {relative.as_posix()}")
    return messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Copy missing or changed shared files")
    args = parser.parse_args()
    try:
        problems = synchronize(SKILLS, write=args.write)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("Shared Slidev scaffolding is in sync.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
