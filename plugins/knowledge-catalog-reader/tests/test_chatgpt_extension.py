"""Exercise the sidebar, conversation tab and settings through MCP as a native host would."""

import asyncio
from pathlib import Path
import sys

from mcp.shared.memory import create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import main
from chatgpt_settings import READ, UPDATE


def test_native_entrypoints_and_per_profile_settings(tmp_path, monkeypatch):
    from reader_projects import google_page

    class FakeGoogle:
        async def get(self, url, *, params):
            return {"projects": [{"projectId": "catalog-west", "displayName": "West", "state": "ACTIVE"}]}

    async def project_page(api, token):
        return await google_page(FakeGoogle(), token)

    monkeypatch.setattr("google_catalog.google_page", project_page)

    async def run():
        async with create_connected_server_and_client_session(main.create_server()) as client:
            init = await client.initialize()
            assert init.capabilities.extensions["openai/settings"] == {"readTool": READ, "updateTool": UPDATE}
            assert "openai/mentions" in init.capabilities.extensions
            tools = {t.name: t for t in (await client.list_tools()).tools}
            assert [name for name, tool in tools.items() if "openai/ui" in (tool.meta or {})] == ["open_catalog_reader"]
            entrypoint = tools["open_catalog_reader"]
            assert entrypoint.meta["openai/ui"]["entrypoints"] == [{"type": "global"}, {"type": "thread"}]
            assert not entrypoint.inputSchema.get("required")
            assert not (await client.call_tool(entrypoint.name, {})).isError
            resource = (await client.read_resource(entrypoint.meta["ui"]["resourceUri"])).contents[0]
            assert resource.mimeType == "text/html;profile=mcp-app"
            assert resource.meta["openai/ui"] == {"availableDisplayModes": ["inline", "fullscreen"],
                                                  "preferredDisplayMode": "inline"}
            preferences = (await client.call_tool(READ, {})).structuredContent
            assert set(tools[READ].outputSchema["required"]) >= {"schema", "values"}
            assert preferences["values"] == {"project": "", "location": "", "project_choice": ""}
            assert preferences["schema"]["properties"]["project_choice"]["enum"] == ["", "catalog-west"]
            assert preferences["layout"][0]["items"][-1] == {"kind": "tool", "tool": entrypoint.name}
            assert not list(tmp_path.rglob("*.sqlite3"))
            for invalid in ({"unknown": "value"}, {"project": "../escape"}, {"location": "scope/path"},
                            {"project_choice": "../escape"}, {"project_choice": "east-project", "project": "west-project"}, {}):
                assert (await client.call_tool(UPDATE, {"set": invalid})).isError
            for change in ({"project_choice": "catalog-west"}, {"location": "us-west1"}):
                assert not (await client.call_tool(UPDATE, {"set": change})).isError

        # A fresh process constructs a fresh MCP server. The next default view
        # uses both saved fields, but explicit calls never inherit another scope.
        async with create_connected_server_and_client_session(main.create_server()) as fresh:
            defaults = {"project": "catalog-west", "location": "us-west1"}
            assert (await fresh.call_tool(READ, {})).structuredContent["values"] == {**defaults, "project_choice": "catalog-west"}
            assert (await fresh.call_tool("open_catalog_reader", {})).structuredContent["scope"] == defaults
            other = {"project": "catalog-east"}
            assert (await fresh.call_tool("open_catalog_reader", other)).structuredContent["scope"] == other
            assert (await fresh.call_tool(UPDATE, {"set": {"project": ""}})).structuredContent["values"] == {
                "project": "", "location": "us-west1", "project_choice": ""}

        monkeypatch.setenv("KC_HOME", str(tmp_path / "another-user"))
        async with create_connected_server_and_client_session(main.create_server()) as other_profile:
            assert (await other_profile.call_tool("open_catalog_reader", {})).structuredContent["scope"] == {}

    monkeypatch.setenv("KC_HOME", str(tmp_path / "user"))
    asyncio.run(run())
