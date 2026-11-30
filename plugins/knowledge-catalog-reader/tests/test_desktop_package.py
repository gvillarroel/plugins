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
    # A launcher may inherit another Python runtime's standard library on PYTHONPATH.
    # The extension must start with its own packages while keeping its adjacent modules.
    foreign_runtime = profile / "Host Python"
    foreign_runtime.mkdir(parents=True)
    (foreign_runtime / "typing.py").write_text("raise RuntimeError('host typing leaked')\n", encoding="utf8")
    environment["PYTHONPATH"] = str(foreign_runtime)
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
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert {"open_catalog_reader", "find_catalog_domains", "get_domain_consumption"} <= tools.keys()
                opened = await session.call_tool("open_catalog_reader", {})
                assert not opened.isError and opened.structuredContent["state"] == "reader_home"
                resource = tools["open_catalog_reader"].meta["ui"]["resourceUri"]
                card, = (await session.read_resource(resource)).contents
                assert card.mimeType == "text/html;profile=mcp-app" and "Browse domains" in card.text
                for version in ("v1", "v2"):
                    previous = f"ui://knowledge-catalog-reader/consumption-{version}.html"
                    assert resource != previous
                    saved, = (await session.read_resource(previous)).contents
                    assert saved.text == card.text and saved.mimeType == card.mimeType
                result = await session.call_tool("find_catalog_domains", {})
                if local_catalog:
                    assert not result.isError, result.content
                    assert result.structuredContent["domains"] == []
                    project = os.environ.get("KC_READER_LIVE_GOOGLE_TEST_PROJECT")
                    if project:
                        region = os.environ.get("KC_READER_LIVE_GOOGLE_TEST_LOCATION", "us-central1")
                        page = await session.call_tool("find_catalog_domains", {
                            "connection": "google", "project": project, "location": region,
                        })
                        assert not page.isError, page.content
                        data = page.structuredContent
                        assert data["connection"] == "google" and data["backend"] == "gcloud"
                        assert all(row["project"] == project and row["location"] == region for row in data["domains"])
                        domain_id = os.environ.get("KC_READER_LIVE_GOOGLE_TEST_DOMAIN")
                        if domain_id:
                            domain = next(row for row in data["domains"] if row["id"] == domain_id)
                            counts = await session.call_tool("get_catalog_counts", {"reference": domain["reference"],
                                "revision": domain["revision"], "connection": "google"})
                            assert not counts.isError and counts.structuredContent["origin"] == "google_bigquery_counts"
                            analysis = await session.call_tool("get_domain_consumption", {"reference": domain["reference"],
                                "revision": domain["revision"], "kind": "analysis", "status": "pending", "connection": "google"})
                            assert not analysis.isError, analysis.content
                            graph_call = analysis.structuredContent["records"][0]["read_graph"]
                            assert graph_call["arguments"]["connection"] == "google"
                            graph = await session.call_tool(graph_call["tool"], graph_call["arguments"])
                            assert not graph.isError and graph.structuredContent["state"] == "ontology_graph"
                else:
                    assert result.isError
                    assert "KC_READER_MCP_URL" in result.content[0].text

    asyncio.run(run())
