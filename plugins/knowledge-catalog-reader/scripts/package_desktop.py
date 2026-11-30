"""Package the marketplace reader and its locked dependencies for Claude Desktop."""

import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]


def package(output):
    plugin = json.loads((ROOT / "plugin.json").read_bytes())
    config = json.loads((ROOT / "mcp.json").read_bytes())["mcpServers"]
    (launch,) = config.values()
    # A UV desktop bundle keeps its lock and pyproject at the root.
    args = [arg.replace("${PLUGIN_ROOT}/server", "${__dirname}") for arg in launch["args"]]
    manifest = {
        "manifest_version": "0.4", "name": plugin["name"], "display_name": "Knowledge Catalog Reader",
        "version": plugin["version"], "description": plugin["description"], "author": plugin["author"],
        "server": {"type": "uv", "entry_point": "main.py",
                   "mcp_config": {"command": launch["command"], "args": args}},
        "tools_generated": True,
    }
    payload = {"manifest.json": json.dumps(manifest, indent=2).encode(), "README.md": (ROOT / "README.md").read_bytes()}
    for guide in sorted((ROOT / "skills/consume-catalog-domain/references").glob("*.md")):
        payload[guide.relative_to(ROOT).as_posix()] = guide.read_bytes()
    server = ROOT / "server"
    for path in [server / "pyproject.toml", server / "uv.lock", server / "card.html",
                 server / "card.bundle.js", server / "NOTICES.txt", *sorted(server.glob("*.py"))]:
        payload[path.name] = path.read_bytes()
    for path in sorted((server / "ontology_projection").glob("*.py")):
        payload[path.relative_to(server).as_posix()] = path.read_bytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w") as bundle:
        for name, data in payload.items():
            bundle.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    package(parser.parse_args().output)
