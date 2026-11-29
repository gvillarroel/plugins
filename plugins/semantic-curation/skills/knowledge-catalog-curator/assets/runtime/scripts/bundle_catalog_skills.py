"""Rebuild the two unmodified Google skill sources and Apache license from an immutable revision."""

import hashlib
import io
import json
import urllib.request
import zipfile
from pathlib import Path

REPO = "GoogleCloudPlatform/data-agent-kit-plugin"
REVISION = "716f429da2671acbb1faaa3944948ff9e86c5cd4"
DESTINATION = Path(__file__).resolve().parents[1] / "src/knowledge_catalog/data_agent_kit.zip"


def build():
    tree_url = f"https://api.github.com/repos/{REPO}/git/trees/{REVISION}?recursive=1"
    with urllib.request.urlopen(tree_url, timeout=30) as response:
        tree = json.load(response)
    if tree["sha"] != REVISION or tree.get("truncated"):
        raise ValueError("Incomplete Google skill tree")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for entry in sorted(tree["tree"], key=lambda e: e["path"]):
            path = entry["path"]
            if entry["type"] != "blob" or not (
                path in {"LICENSE", "NOTICE"}
                or path.startswith(("skills/discover-assets/", "skills/curate-context/"))
            ):
                continue
            url = f"https://raw.githubusercontent.com/{REPO}/{REVISION}/{path}"
            with urllib.request.urlopen(url, timeout=30) as response:
                data = response.read()
            if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != entry["sha"]:
                raise ValueError(f"Unexpected Git blob for {path}")
            member = zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    payload = output.getvalue()
    DESTINATION.write_bytes(payload)
    print(hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    build()
