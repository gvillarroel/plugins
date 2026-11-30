"""Build or verify the offline MCP library from the plugin's independent, editable skill copies."""

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PLUGIN = Path(__file__).resolve().parents[3]
RUNTIME = Path("skills/knowledge-catalog-curator/assets/runtime")
MEMBER = "src/knowledge_catalog/skill_copies.zip"
EXCLUDED = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".DS_Store",
    ".coverage",
}


def build_archive(plugin):
    source = plugin / "skill-copies.json"
    manifest = json.loads(source.read_bytes())
    names = [entry["name"] for entry in manifest["skills"]]
    folders = {path.name for path in (plugin / "skills").glob("kc-*") if path.is_dir()}
    if (
        manifest["schema_version"] != 1
        or not names
        or set(names) != folders
        or len(names) != len(folders)
        or any(not re.fullmatch(r"kc-[a-z0-9]+(?:-[a-z0-9]+)*", name) for name in names)
    ):
        raise ValueError(
            "The manifest must identify each independent kc-* skill directory exactly once."
        )

    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:

        def put(key, content):
            info = ZipInfo(key, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=ZIP_DEFLATED)

        put("skill-copies.json", source.read_bytes())
        for name in sorted(names):
            directory = plugin / "skills" / name
            if directory.is_symlink() or not (directory / "SKILL.md").is_file():
                raise ValueError(f"Missing independent skill at {name}.")
            for parent, children, files in os.walk(directory):
                children[:] = sorted(
                    child for child in children if child not in EXCLUDED
                )
                if any((Path(parent) / child).is_symlink() for child in children):
                    raise ValueError(f"Linked directory in {name}.")
                for file in sorted(files):
                    path = Path(parent) / file
                    if file in EXCLUDED or path.suffix in {".pyc", ".pyo"}:
                        continue
                    if path.is_symlink() or not path.resolve().is_relative_to(
                        directory.resolve()
                    ):
                        raise ValueError(f"Linked file in {name}.")
                    put(
                        f"skills/{name}/{path.relative_to(directory).as_posix()}",
                        path.read_bytes(),
                    )
    return output.getvalue()


def _inventory_hash(files):
    serialized = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest()


def _same_archive_contents(saved, rebuilt):
    """Deflate encoders may differ across hosts even when every shipped file is identical."""
    with ZipFile(io.BytesIO(saved)) as original, ZipFile(io.BytesIO(rebuilt)) as current:
        if original.namelist() != current.namelist():
            return False
        for left, right in zip(original.infolist(), current.infolist(), strict=True):
            fields = ("create_system", "external_attr", "date_time", "compress_type", "file_size")
            if any(getattr(left, name) != getattr(right, name) for name in fields):
                return False
            if original.read(left) != current.read(right):
                return False
    return True


def _replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        pending = Path(tmp.name)
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def synchronize(plugin, *, write=False):
    """Refresh only the generated ZIP and its own entry in the sealed runtime inventory."""
    data = build_archive(plugin)
    sha = hashlib.sha256(data).hexdigest()
    root = plugin / RUNTIME
    dest = root / MEMBER
    index = root / "bundle.json"
    original = index.read_bytes()
    manifest = json.loads(original)
    files = manifest["files"]
    if manifest["schema_version"] != 1 or _inventory_hash(files) != manifest["sha256"]:
        raise ValueError("The runtime inventory has an invalid signature.")
    saved = dest.read_bytes() if dest.is_file() else None
    new_zip = saved != data
    if new_zip and saved is not None:
        saved_sha = hashlib.sha256(saved).hexdigest()
        if files.get(MEMBER) == saved_sha and _same_archive_contents(saved, data):
            return len(saved), saved_sha
    new_inventory = files.get(MEMBER) != sha
    if (new_zip or new_inventory) and not write:
        raise ValueError(
            "The portable skill copies are outdated. Run this script with --write."
        )
    if new_zip:
        _replace(dest, data)
    if new_inventory:
        if index.read_bytes() != original:
            raise ValueError(
                "The runtime inventory changed during this build. Retry the skill update."
            )
        files[MEMBER] = sha
        manifest["sha256"] = _inventory_hash(files)
        _replace(index, (json.dumps(manifest, indent=2) + "\n").encode())
    return len(data), sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--write",
        action="store_true",
        help="Update the generated ZIP and its runtime checksum.",
    )
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify the generated ZIP and its inventory entry (default).",
    )
    args = parser.parse_args()
    try:
        size, digest = synchronize(PLUGIN, write=args.write)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(f"{MEMBER}: {size} bytes, SHA-256 {digest}")


if __name__ == "__main__":
    main()
