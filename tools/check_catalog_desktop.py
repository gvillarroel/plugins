# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==1.30.0"]
# ///
"""Verify the first screen of a released Knowledge Catalog desktop extension."""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from mcp import ClientSession, StdioServerParameters, stdio_client


OPEN = {"knowledge-catalog-domains": "list_domains", "knowledge-catalog-reader": "open_catalog_reader"}


async def check(bundle, profile):
    extension = profile / "Installed extension"
    with ZipFile(bundle) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        tool_name = OPEN[manifest["name"]]
        archive.extractall(extension)
    config = manifest["server"]["mcp_config"]
    if config["command"] != "uv":
        raise ValueError("Expected the released uv desktop launcher.")
    settings = {k: str(v["default"]).lower() if isinstance(v["default"], bool) else str(v["default"])
                for k, v in manifest.get("user_config", {}).items() if "default" in v}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("KC_", "GCLOUD_", "CLOUDSDK_", "GOOGLE_"))}
    # Preserve the desktop's dependency cache while isolating its editorial data and Google profile.
    env.update(KC_HOME=str(profile / "Catalog"), CLOUDSDK_CONFIG=str(profile / "Cloud"),
               KC_GCLOUD_PATH=str(profile / "missing-gcloud"), GOOGLE_APPLICATION_CREDENTIALS=str(profile / "missing-adc"))
    for key, value in config.get("env", {}).items():
        for setting, default in settings.items():
            value = value.replace("${user_config." + setting + "}", default)
        env[key] = value.replace("${__dirname}", str(extension))
    params = StdioServerParameters(command=config["command"],
                                  args=[arg.replace("${__dirname}", str(extension)) for arg in config["args"]],
                                  cwd=str(profile), env=env)
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        if tool_name not in tools:
            raise ValueError(f"{tool_name} is missing. Install the current extension.")
        uri = tools[tool_name].meta["ui"]["resourceUri"]
        card, = (await session.read_resource(uri)).contents
        if card.mimeType != "text/html;profile=mcp-app" or "Knowledge Catalog" not in card.text:
            raise ValueError(f"{uri} did not return the Knowledge Catalog MCP App.")
        result = await session.call_tool(tool_name, {})
        if result.isError or not isinstance(result.structuredContent, dict):
            raise ValueError(f"{tool_name} did not return a first screen in the empty profile.")
        if tool_name == "list_domains" and result.structuredContent.get("domains") != []:
            raise ValueError("The isolated directory did not start empty.")
        print(f"{manifest['name']} {manifest['version']} — {tool_name} — {uri}")
        print(f"PASS: retrieved {len(card.text.encode())} bytes of UI and opened a fresh profile without Google credentials.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="A trusted .mcpb downloaded from the project release")
    parser.add_argument("--sha256", help="Check the release checksum before running the bundle")
    args = parser.parse_args()
    if args.sha256 and hashlib.sha256(args.bundle.read_bytes()).hexdigest() != args.sha256.lower():
        parser.exit(2, "The extension does not match the expected SHA-256. Download it again.\n")
    with TemporaryDirectory(prefix="Knowledge Catalog check ") as folder:
        try:
            asyncio.run(asyncio.wait_for(check(args.bundle, Path(folder)), timeout=300))
        except TimeoutError:
            sys.exit("The extension took over five minutes to start. Check uv, network access and the desktop logs.")


if __name__ == "__main__":
    main()
