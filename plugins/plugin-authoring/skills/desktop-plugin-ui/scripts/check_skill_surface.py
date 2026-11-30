"""Inventory conventionally packaged skills and compare same-name shipped trees."""

import argparse
import hashlib
import os
import stat
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path


def discover(root):
    """Skill IDs are immediate directory names under skills/ with a SKILL.md."""
    if not root.is_dir():
        raise ValueError(f"Plugin root is not a directory: {root}")
    try:
        children = sorted((root / "skills").iterdir(), key=lambda path: path.name)
    except FileNotFoundError:
        return {}
    skills = {}
    for child in children:
        try:
            marker = (child / "SKILL.md").stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if not stat.S_ISREG(marker.st_mode):
            raise ValueError(f"Expected a regular skill manifest: {child / 'SKILL.md'}")
        skills[child.name] = child
    return skills


def tree_entries(path, relative="."):
    info = path.lstat()
    mode = info.st_mode
    if stat.S_ISLNK(mode) or getattr(info, "st_reparse_tag", None) == getattr(
        stat, "IO_REPARSE_TAG_MOUNT_POINT", -1
    ):
        yield relative, ("link", os.readlink(path))
    elif stat.S_ISDIR(mode):
        yield relative, ("directory", mode & 0o111)
        for child in sorted(path.iterdir(), key=lambda item: item.name):
            name = child.name if relative == "." else f"{relative}/{child.name}"
            yield from tree_entries(child, name)
    elif stat.S_ISREG(mode):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        yield relative, ("file", mode & 0o111, digest.digest())
    else:
        raise ValueError(f"Unsupported filesystem entry in skill: {path}")


def check(primary, others, expected):
    primary = primary.resolve(strict=True)
    comparisons = {path.resolve(strict=True) for path in others} - {primary}
    roots = [primary, *sorted(comparisons, key=str)]
    inventories = {root: discover(root) for root in roots}
    by_name = defaultdict(list)
    for root, skills in inventories.items():
        print(f"{root} ({len(skills)} skills)")
        for name, path in skills.items():
            print(f"  {name}")
            by_name[name].append(path)

    mismatch = False
    if expected is not None:
        actual = set(inventories[primary])
        missing = sorted(set(expected) - actual)
        unexpected = sorted(actual - set(expected))
        mismatch = bool(missing or unexpected)
        print("Expected surface:", "mismatch" if mismatch else "matches")
        if missing:
            print("  Missing:", ", ".join(missing))
        if unexpected:
            print("  Unexpected:", ", ".join(unexpected))

    collisions = [(name, paths) for name, paths in sorted(by_name.items()) if len(paths) > 1]
    if collisions:
        print("Same-name comparison includes paths, file bytes, link targets and execute bits visible on this filesystem.")
        print("Link targets are compared as stored. Files reachable only through links are outside the comparison.")
        for name, paths in collisions:
            trees = {path: dict(tree_entries(path)) for path in paths}
            for left, right in combinations(paths, 2):
                first, second = trees[left], trees[right]
                if first == second:
                    print(f"  Identical tree: {name} | {left} | {right}")
                else:
                    print(f"  Distinct variants: {name} | {left} | {right}")
                    differing = sorted(key for key in first.keys() | second.keys() if first.get(key) != second.get(key))
                    print(f"    {len(differing)} differing paths; first: {differing[0]}")
    elif comparisons:
        print("No same-name skills.")
    return int(mismatch)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plugin", type=Path, help="Plugin directory containing conventional skills/<name>/SKILL.md entries")
    parser.add_argument("--compare", metavar="OTHER", action="extend", nargs="+", type=Path, default=[],
                        help="Additional plugin directories to inventory and compare")
    parser.add_argument("--expect", metavar="NAME", nargs="*",
                        help="Exact expected skill directory names for PLUGIN. Supply the flag alone for an empty surface.")
    args = parser.parse_args()
    try:
        return check(args.plugin, args.compare, args.expect)
    except (OSError, ValueError) as error:
        print(f"Skill scan failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
