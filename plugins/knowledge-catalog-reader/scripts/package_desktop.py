"""Package the marketplace reader and its locked dependencies for Claude Desktop."""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo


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
        "user_config": {
            "use_google_cloud": {
                "type": "boolean", "title": "Use Google Cloud APIs directly", "default": False,
                "description": "Use the signed-in gcloud account to read published domains. Leave unchecked to use the configured connection.",
            },
            "google_projects": {
                "type": "string", "title": "Google projects", "default": "",
                "description": "Comma-separated project IDs or project numbers for Google discovery. Leave empty to use existing discovery settings.",
            },
            "google_locations": {
                "type": "string", "title": "Google locations", "default": "",
                "description": "Comma-separated Google Cloud locations, such as us-central1, europe-west1. Leave empty to use existing discovery settings.",
            },
            "gcloud_path": {
                "type": "string", "title": "Google Cloud CLI executable", "default": "",
                "description": "Optional absolute path to gcloud (gcloud.cmd on Windows) if the desktop cannot find the installation.",
            },
        },
        "server": {"type": "uv", "entry_point": "main.py",
                   "mcp_config": {"command": launch["command"], "args": args, "env": {
                       "KC_READER_DESKTOP_GCLOUD": "${user_config.use_google_cloud}",
                       "KC_READER_DESKTOP_PROJECTS": "${user_config.google_projects}",
                       "KC_READER_DESKTOP_LOCATIONS": "${user_config.google_locations}",
                       "KC_READER_DESKTOP_GCLOUD_PATH": "${user_config.gcloud_path}",
                   }}},
        "tools_generated": True,
        "prompts_generated": True,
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
            # The payload is about 1 MiB. Stored entries make the release identical
            # across the zlib implementations shipped with different Python runtimes.
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    package(output)
    print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output.name}")
