"""Exercise the distributed desktop bundle from a fresh host profile."""

import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZIP_STORED, ZipFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest


PLUGIN = Path(__file__).resolve().parents[1]


def test_desktop_release_does_not_depend_on_zip_host_or_compression_library(tmp_path):
    output = tmp_path / "reader.mcpb"
    subprocess.run([sys.executable, str(PLUGIN / "scripts/package_desktop.py"), str(output)], cwd=tmp_path, check=True)
    with ZipFile(output) as archive:
        for info in archive.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.create_system == 3 and info.external_attr == 0o100644 << 16
            assert info.compress_type == ZIP_STORED


@pytest.mark.parametrize("local_catalog", [False, True], ids=["unconfigured", "explicit-curator"])
def test_extracted_desktop_bundle(tmp_path, local_catalog):
    bundle = tmp_path / "reader.mcpb"
    installed = tmp_path / "Claude Extensions" / "Knowledge Catalog Reader"
    subprocess.run([sys.executable, str(PLUGIN / "scripts/package_desktop.py"), str(bundle)],
                   check=True, cwd=tmp_path)
    with ZipFile(bundle) as archive:
        archive.extractall(installed)
    manifest = json.loads((installed / "manifest.json").read_bytes())
    assert (installed / manifest["server"]["entry_point"]).is_file()
    launch = manifest["server"]["mcp_config"]

    profile = tmp_path / "Fresh User"
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith("KC_") and key.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    environment.update(CODEX_HOME=str(profile / "codex"), CLAUDE_CONFIG_DIR=str(profile / "claude"),
                       KC_HOME=str(profile / "catalog workspace"))
    if local_catalog:
        environment["KC_READER_PLUGIN_ROOT"] = str(PLUGIN.parent / "semantic-curation")
    else:
        environment["KC_READER_BACKEND"] = "catalog"

    params = StdioServerParameters(
        command=launch["command"],
        args=[arg.replace("${__dirname}", str(installed)) for arg in launch["args"]],
        env=environment, cwd=str(tmp_path),
    )

    async def run():
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(minutes=3)) as session:
                await session.initialize()
                tools = {tool.name for tool in (await session.list_tools()).tools}
                assert {"find_catalog_domains", "get_domain_consumption"} <= tools
                result = await session.call_tool("find_catalog_domains", {})
                if local_catalog:
                    assert not result.isError, result.content
                    assert result.structuredContent["domains"] == []
                else:
                    assert result.isError
                    assert "KC_READER_MCP_URL" in result.content[0].text

    asyncio.run(run())
