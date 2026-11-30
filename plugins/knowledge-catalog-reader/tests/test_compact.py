"""Compare published MCP descriptors and call results with FastMCP's default JSON representation."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

from mcp.shared.memory import create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import main
from hosted_reader import oauth_settings
from reader import _tool


def test_only_generated_reader_actions_gain_the_active_connection(monkeypatch):
    reference = {"reference": "@research"}

    async def value(*args, **kwargs):
        external = _tool("read_domain_document", {"source_id": "book"})
        recorded = {"server": "knowledge-catalog-reader", "tool": "read_catalog_graph", "arguments": reference.copy()}
        return {"external": external, "recorded_value": recorded,
                "action": _tool("read_catalog_graph", reference, server="knowledge-catalog-reader")}

    monkeypatch.setattr(main, "read_catalog_value", value)

    async def run():
        async with create_connected_server_and_client_session(main.create_server()) as client:
            result = await client.call_tool("read_catalog_record", {**reference, "revision": 1,
                "content_key": "record/source/book", "status": "pending", "connection": "google"})
            data = result.structuredContent
            assert data["action"]["arguments"] == {**reference, "connection": "google"}
            assert data["recorded_value"]["arguments"] == reference
            assert data["external"]["arguments"] == {"source_id": "book"}
    asyncio.run(run())


def test_compact_tools_preserve_protocol_schemas_metadata_and_every_json_value(monkeypatch):
    lookup = {"domain_id":"research", "id":"research", "title":"Niño 📚", "reference":"kc-domain://catalog/research"}
    data = {"domains":[lookup], "text":'Line 1\n“東京” \\ "line 2"', "items":[None, False, True, 0, -3.5, "", [], {}]}
    ref = {"reference":"@research","revision":1,"status":"pending","origin":"google"}
    key = {**ref, "content_key":"record/source/book"}
    calls = {"find_catalog_domains": ("find_domains", {}),
             "get_domain_consumption": ("consumption", ref),
             "read_catalog_record": ("read_catalog_value", key),
             "read_catalog_citation": ("read_citation", {**key,"citation_index":0}),
             "read_catalog_document": ("read_record_document", {**key,"citation_index":0})}
    for handler, _ in calls.values():
        monkeypatch.setattr(main, handler, AsyncMock(return_value=data))

    @asynccontextmanager
    async def connector():
        yield AsyncMock(side_effect=AssertionError)

    settings = oauth_settings({"KC_OAUTH_ISSUER":"https://issuer.example.test/", "KC_OAUTH_SUBJECT":"someone",
                               "KC_OAUTH_JWKS_URL":"https://issuer.example.test/keys",
                               "KC_OAUTH_RESOURCE":"https://reader.example.test/mcp"})
    compact = main.create_server(connector=connector, **settings)
    monkeypatch.setattr(main, "json_tool", lambda server, **opts: server.tool(structured_output=True, **opts))
    original = main.create_server(connector=connector, **settings)

    async def compare():
        async with (create_connected_server_and_client_session(original) as before,
                    create_connected_server_and_client_session(compact) as after):
            assert (await before.list_tools()).tools == (await after.list_tools()).tools
            for name, (_, args) in calls.items():
                old, new = await before.call_tool(name, args), await after.call_tool(name, args)
                assert not old.isError and not new.isError
                assert json.loads(old.content[0].text) == new.structuredContent == old.structuredContent == data
                block, = new.content
                assert block.type == "text" and json.loads(block.text) == new.structuredContent
                assert block.text == json.dumps(data, ensure_ascii=False, separators=(",", ":"))
                assert len(block.text.encode()) < len(old.content[0].text.encode())
            mention = await after.call_tool("mention_catalog_domains", {"query":"research"})
            assert not mention.isError and mention.content == []
            assert mention.structuredContent["items"][0]["uri"] == lookup["reference"]
            monkeypatch.setattr(main, "read_catalog_value", AsyncMock(return_value={}))
            empty = await after.call_tool("read_catalog_record", key)
            assert empty.content[0].text == "{}" and empty.structuredContent == {}
    asyncio.run(compare())
