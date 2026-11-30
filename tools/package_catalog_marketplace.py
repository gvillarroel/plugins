"""Build the portable Knowledge Catalog marketplace from a Git revision."""

import argparse
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ("knowledge-catalog-reader", "semantic-curation")
MANIFESTS = (".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json")
DESKTOP_CHECK = "tools/check_catalog_desktop.py"


def filter_marketplace(data):
    manifest = json.loads(data)
    entries = [entry for entry in manifest["plugins"] if entry["name"] in PLUGINS]
    if sorted(entry["name"] for entry in entries) != sorted(PLUGINS):
        raise ValueError("The marketplace must declare both Knowledge Catalog plugins exactly once.")
    for entry in entries:
        expected = "./plugins/" + entry["name"]
        if entry["source"] not in (expected, {"source": "local", "path": expected}):
            raise ValueError(f"The marketplace source for {entry['name']} must be {expected}.")
    manifest["plugins"] = entries
    return (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def readme(commit):
    guide = f"https://github.com/gvillarroel/plugins/blob/{commit}/docs/knowledge-catalog-desktop.md"
    return f"""# Knowledge Catalog marketplace

Extract the entire ZIP into a folder you can keep. Select that folder when adding
a local marketplace. Install **Knowledge Catalog Reader** to browse published
domains or **Semantic Curation** to manage an editorial workspace.

To register this folder from a terminal, open it and run
`codex plugin marketplace add ./.` for Codex or `claude plugin marketplace add ./.`
for Claude Code. The marketplace is named `gvillarroel-plugins`. If you already use that marketplace from GitHub,
keep its source and install Reader from the existing directory entry.

In ChatGPT Desktop Work, select a local project and restart the app after
registering the marketplace. Open **Plugins Directory > gvillarroel-plugins >
Knowledge Catalog Reader** and choose **Install**. Start a new local chat,
select Knowledge Catalog Reader and ask: **Use Knowledge Catalog Reader's
open_catalog_reader tool and show its interactive card.**

The marketplace plugins use `uv` to start their local MCP servers. The first
launch needs network access to install the locked Python dependencies.
To test the Reader's first screen from this folder, run
`uv run --python 3.12 tools/check_catalog_desktop.py plugins/knowledge-catalog-reader --native-entrypoints`.
[Open the interface in your chat application]({guide}).
""".encode("utf-8")


def write_entry(bundle, name, data, executable=False):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (0o100755 if executable else 0o100644) << 16
    bundle.writestr(entry, data, compress_type=ZIP_DEFLATED)


def package(revision, output):
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
        cwd=ROOT, text=True,
    ).strip()
    paths = [*MANIFESTS, DESKTOP_CHECK, *("plugins/" + name for name in PLUGINS)]
    snapshot = subprocess.check_output(["git", "archive", "--format=tar", commit, "--", *paths], cwd=ROOT)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
        pending = Path(temporary.name)
    try:
        with tarfile.open(fileobj=io.BytesIO(snapshot), mode="r:") as tree, ZipFile(pending, "w") as bundle:
            for member in tree:
                if member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError(f"Unsupported Git entry in the distribution: {member.name}")
                data = tree.extractfile(member).read()
                if member.name in MANIFESTS:
                    data = filter_marketplace(data)
                write_entry(bundle, member.name, data, executable=bool(member.mode & 0o111))
            write_entry(bundle, "README.md", readme(commit))
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD", help="Git commit, branch or tag to package")
    parser.add_argument("output", type=Path, help="Destination ZIP file")
    args = parser.parse_args()
    package(args.revision, args.output)
    print(f"{hashlib.sha256(args.output.read_bytes()).hexdigest()}  {args.output.name}")
