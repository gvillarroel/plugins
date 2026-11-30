"""Build the offline MCP guide library from the declared source files."""

import argparse
import hashlib
import io
import json
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PLUGIN = Path(__file__).resolve().parents[3]
RUNTIME = Path("skills/knowledge-catalog-curator/assets/runtime")
MEMBER = "src/knowledge_catalog/skill_copies.zip"
ALIASES = {
    "kc-knowledge-catalog-curator": "knowledge-catalog-curator",
    "kc-knowledge-catalog-domains": "knowledge-catalog-domains",
}


def _guide_member(plugin, name, directory, relative):
    parts = relative.split("/")
    if any(not part or part.startswith(".") or "\\" in part or ":" in part for part in parts):
        raise ValueError(f"Invalid guide member: {relative}")
    if name in ALIASES and not (
        relative in {"SKILL.md", "agents/openai.yaml"}
        or (len(parts) == 2 and parts[0] == "references" and parts[1].endswith(".md"))
    ):
        raise ValueError(f"The catalog guide only exports its named documents: {relative}")
    if name == "kc-knowledge-catalog-curator" and relative == "references/security.md":
        path = directory / "assets/runtime/SECURITY.md"
    else:
        path = directory.joinpath(*parts)
    if path.resolve() != path or not path.is_file() or not path.is_relative_to(plugin):
        raise ValueError(f"Missing or linked guide file: {path}")
    content = path.read_bytes()
    if name in ALIASES and relative == "SKILL.md":
        # Use the stable MCP name and sibling URI paths in the portable edition.
        canonical = ALIASES[name]
        content = content.replace(f"name: {canonical}\n".encode(), f"name: {name}\n".encode(), 1)
        content = content.replace(b"](assets/runtime/SECURITY.md)", b"](references/security.md)")
        for alias, sibling in ALIASES.items():
            content = content.replace(f"](../{sibling}/".encode(), f"](../{alias}/".encode())
    return content


def build_archive(plugin):
    plugin = plugin.resolve()
    source = plugin / "skill-copies.json"
    manifest = json.loads(source.read_bytes())
    names = [entry["name"] for entry in manifest["skills"]]
    inputs = manifest["packaging"]
    if (
        manifest["schema_version"] != 1
        or not names
        or set(inputs) != set(names)
        or len(set(names)) != len(names)
        or any(not re.fullmatch(r"kc-[a-z0-9]+(?:-[a-z0-9]+)*", name) for name in names)
    ):
        raise ValueError("Each portable guide must have one resource ID and one packaging entry.")

    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:

        def put(key, content):
            info = ZipInfo(key, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, compress_type=ZIP_DEFLATED)

        # Clients consume the same index regardless of where the source files are maintained.
        public_index = {"schema_version": manifest["schema_version"], "skills": manifest["skills"]}
        put("skill-copies.json", (json.dumps(public_index, indent=2) + "\n").encode())
        for name in sorted(names):
            spec = inputs[name]
            locations = {f"skills/{name}", f"guides/{name}"}
            if name in ALIASES:
                locations = {f"skills/{ALIASES[name]}"}
            if spec["directory"] not in locations:
                raise ValueError(f"Invalid source directory for {name}.")
            directory = plugin / spec["directory"]
            files = spec["files"]
            if files != sorted(set(files)) or "SKILL.md" not in files:
                raise ValueError(f"Expected a sorted list of unique files including SKILL.md for {name}.")
            for relative in files:
                content = _guide_member(plugin, name, directory, relative)
                put(f"skills/{name}/{relative}", content)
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
