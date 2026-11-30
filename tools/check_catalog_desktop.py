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
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


OPEN = {"knowledge-catalog-domains": "list_domains", "semantic-curation": "list_domains",
        "knowledge-catalog-reader": "open_catalog_reader"}


async def check(bundle, profile, emit_fixture=None, native_entrypoints=False, cold_start=False):
    if bundle.is_dir():
        extension = bundle.resolve()
        manifest = json.loads((extension / ".codex-plugin/plugin.json").read_bytes())
        server_file = extension / manifest["mcpServers"]
        config, = json.loads(server_file.read_bytes())["mcpServers"].values()
        placeholder = "${PLUGIN_ROOT}"
    else:
        extension = profile / "Installed extension"
        with ZipFile(bundle) as archive:
            if "manifest.json" not in archive.namelist():
                raise ValueError("Choose the release .mcpb file, or extract the marketplace ZIP and pass its plugin directory.")
            manifest = json.loads(archive.read("manifest.json"))
            if manifest.get("prompts_generated") is not True:
                raise ValueError("The extension does not advertise its generated chat commands.")
            archive.extractall(extension)
        config = manifest["server"]["mcp_config"]
        placeholder = "${__dirname}"
    tool_name = OPEN[manifest["name"]]
    if config["command"] != "uv":
        raise ValueError("Expected the released uv desktop launcher.")
    launcher = shutil.which("uv")
    if not launcher:
        raise ValueError(
            "The uv launcher is missing from this process's PATH. Install uv or add its directory to PATH. "
            "The desktop app can have a different PATH from your shell. Find the absolute path with "
            "(Get-Command uv.exe).Source in PowerShell or command -v uv on macOS/Linux. "
            "For manual MCP configuration, set command to that path and restart the desktop app."
        )
    try:
        from mcp import ClientSession, StdioServerParameters, stdio_client
    except ModuleNotFoundError as error:
        if error.name != "mcp":
            raise
        raise ValueError("Run this check with uv run --python 3.12 check_catalog_desktop.py and the bundle path.") from error
    settings = {k: str(v["default"]).lower() if isinstance(v["default"], bool) else str(v["default"])
                for k, v in manifest.get("user_config", {}).items() if "default" in v}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("KC_", "GCLOUD_", "CLOUDSDK_", "GOOGLE_"))}
    env.update(KC_HOME=str(profile / "Catalog"), CLOUDSDK_CONFIG=str(profile / "Cloud"),
               KC_GCLOUD_PATH=str(profile / "missing-gcloud"), GOOGLE_APPLICATION_CREDENTIALS=str(profile / "missing-adc"))
    if cold_start:
        env.update(UV_CACHE_DIR=str(profile / "uv-cache"),
                   UV_PYTHON_INSTALL_DIR=str(profile / "uv-python"),
                   UV_PYTHON_PREFERENCE="only-managed")
        print("Starting with an empty uv cache and managed Python directory. The first launch needs network access.", flush=True)
    for key, value in config.get("env", {}).items():
        for setting, default in settings.items():
            value = value.replace("${user_config." + setting + "}", default)
        env[key] = value.replace(placeholder, str(extension))
    params = StdioServerParameters(command=launcher,
                                  args=[arg.replace(placeholder, str(extension)) for arg in config["args"]],
                                  cwd=str(extension / config["cwd"] if "cwd" in config else profile), env=env)
    async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
        await session.initialize()
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        if tool_name not in tools:
            raise ValueError(f"{tool_name} is missing. Install the current extension.")
        if native_entrypoints:
            launch = tools[tool_name]
            entries = (launch.meta or {}).get("openai/ui", {}).get("entrypoints", [])
            if not {"global", "thread"} <= {entry.get("type") for entry in entries}:
                raise ValueError(f"{tool_name} did not register both ChatGPT launch locations.")
            if launch.inputSchema.get("required"):
                raise ValueError(f"{tool_name} requires arguments that the sidebar cannot supply on launch.")
        uri = tools[tool_name].meta["ui"]["resourceUri"]
        card, = (await session.read_resource(uri)).contents
        if card.mimeType != "text/html;profile=mcp-app" or "Knowledge Catalog" not in card.text:
            raise ValueError(f"{uri} did not return the Knowledge Catalog MCP App.")
        result = await session.call_tool(tool_name, {})
        if result.isError or not isinstance(result.structuredContent, dict):
            raise ValueError(f"{tool_name} did not return a first screen in the empty profile.")
        if tool_name == "list_domains" and result.structuredContent.get("domains") != []:
            raise ValueError("The isolated directory did not start empty.")
        prompts = {prompt.name for prompt in (await session.list_prompts()).prompts}
        if not {"catalog-open", "catalog-project"} <= prompts:
            raise ValueError("The connector did not advertise the catalog chat commands.")
        sample = {"project": "sample-project", "location": "us-central1"}
        project_prompt = await session.get_prompt("catalog-project", sample)
        instructions = "\n".join(getattr(m.content, "text", "") for m in project_prompt.messages)
        if not all(value in instructions for value in [tool_name, *sample.values()]):
            raise ValueError("The project command did not target the selected project, location and UI tool.")
        if "catalog-view" in prompts:
            panel_tool = "navigate_reader_view" if tool_name == "open_catalog_reader" else "navigate_curator_view"
            if panel_tool not in instructions:
                raise ValueError("The project command did not target the active panel.")
            domain_arg = "reference" if tool_name == "open_catalog_reader" else "domain_id"
            view_args = {"view": "glossary", domain_arg: "harnesses"}
            section = await session.get_prompt("catalog-view", view_args)
            route = "\n".join(getattr(message.content, "text", "") for message in section.messages)
            if not all(value in route for value in (panel_tool, "glossary", "harnesses")):
                raise ValueError("The chat command did not select the requested domain and section.")
        scoped = await session.call_tool(tool_name, sample)
        if scoped.isError:
            raise ValueError("The first screen could not switch projects without credentials.")
        if tool_name == "open_catalog_reader" and scoped.structuredContent.get("scope") != sample:
            raise ValueError("The Reader did not open on the requested project and location.")
        if emit_fixture is not None:
            emit_fixture.parent.mkdir(parents=True, exist_ok=True)
            emit_fixture.write_text(json.dumps({
                "plugin": manifest["name"], "version": manifest["version"], "tool": tool_name,
                "toolInput": {"arguments": {}}, "bundleSha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
                "toolResult": result.model_dump(mode="json", by_alias=True, exclude_none=True),
                "resource": card.model_dump(mode="json", by_alias=True, exclude_none=True),
            }, ensure_ascii=False), encoding="utf-8")
        print(f"{manifest['name']} {manifest['version']} | {tool_name} | {uri}")
        print(f"PASS: retrieved {len(card.text.encode())} bytes of UI and opened a fresh profile without Google credentials.")
        if "catalog-view" in prompts:
            print("PASS: The chat commands target the open panel and preserve the requested scope.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="A trusted release .mcpb or an installed marketplace plugin directory")
    parser.add_argument("--sha256", help="Check the release checksum before running the bundle")
    parser.add_argument("--native-entrypoints", action="store_true",
                        help="Also require ChatGPT sidebar and conversation panel discovery")
    parser.add_argument("--cold-start", action="store_true",
                        help="Start the extension with an empty uv package cache and managed Python directory")
    parser.add_argument("--emit-fixture", type=Path, metavar="FILE",
                        help="Save the packaged HTML and real first tool result for the browser check")
    args = parser.parse_args()
    if not args.bundle.exists():
        parser.error(f"The bundle or plugin directory does not exist: {args.bundle}")
    if args.bundle.is_dir() and (args.sha256 or args.emit_fixture):
        parser.error("--sha256 and --emit-fixture require a packaged .mcpb file.")
    if args.sha256 and hashlib.sha256(args.bundle.read_bytes()).hexdigest() != args.sha256.lower():
        parser.exit(2, "The extension does not match the expected SHA-256. Download it again.\n")
    with TemporaryDirectory(prefix="Knowledge Catalog check ") as folder:
        try:
            probe = check(args.bundle, Path(folder), args.emit_fixture, args.native_entrypoints, args.cold_start)
            asyncio.run(asyncio.wait_for(probe, timeout=300))
        except TimeoutError:
            sys.exit("The extension took over five minutes to start. Check uv, network access and the desktop logs.")
        except (ValueError, OSError, BadZipFile, ExceptionGroup) as error:
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            message = str(error) or type(error).__name__
            if not isinstance(error, (ValueError, OSError, BadZipFile)):
                message = f"{message.rstrip('.')}. Check the server log above."
            sys.exit(f"Desktop check failed: {message}")


if __name__ == "__main__":
    main()
