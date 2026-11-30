"""Project enumeration stays scoped to the actual connection and never walks domain inventories."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys

from mcp.shared.memory import create_connected_server_and_client_session
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIError
from google_catalog import GoogleCatalog
from google_directory import CRM
import main
from reader_projects import google_page


def test_discovery_uses_current_identity_with_google_pagination(monkeypatch):
    tokens = []

    class Google:
        async def get(self, url, *, params):
            assert url == CRM + ":search" and params["query"] == "state:ACTIVE"
            token = params.get("pageToken")
            tokens.append(token)
            if token == "next":
                return {"projects": [{"projectId": "west-project", "state": "ACTIVE"}]}
            if token == "sparse":
                return {"nextPageToken": "next"}
            assert token is None
            return {"projects": [{"projectId": "east-project", "state": "ACTIVE", "displayName": "Eastern"},
                                 {"projectId": "old-project", "state": "DELETE_REQUESTED"}], "nextPageToken": "sparse"}

    @asynccontextmanager
    async def connect(mode=None):
        assert mode == "gcloud"
        yield GoogleCatalog(Google())

    monkeypatch.setattr(main, "connect", connect)
    monkeypatch.setenv("KC_READER_PROJECTS", "another-project")

    async def run():
        async with create_connected_server_and_client_session(main.create_server()) as session:
            advertised = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert advertised["list_reader_projects"].annotations.readOnlyHint
            assert not tokens
            first = (await session.call_tool("list_reader_projects", {})).structuredContent
            assert first["projects"] == [{"project_id": "east-project", "display_name": "Eastern"}]
            assert first["source"] == "google" and first["discovery_note"] is None
            sparse = (await session.call_tool("list_reader_projects", {"page_token": first["next_page_token"]})).structuredContent
            assert not sparse["projects"] and sparse["next_page_token"] == "next"
            last = (await session.call_tool("list_reader_projects", {"page_token": sparse["next_page_token"]})).structuredContent
            assert last["projects"] == [{"project_id": "west-project", "display_name": "west-project"}]
            assert not last["next_page_token"]
            invalid = await session.call_tool("list_reader_projects", {"page_token": "a" * 4097})
            assert invalid.isError
            assert tokens == [None, "sparse", "next"]
    asyncio.run(run())


def test_hosted_lists_only_explicit_deployment_projects(monkeypatch):
    @asynccontextmanager
    async def connector():
        raise AssertionError("Opening a hosted picker must not query the operator's identity")
        yield

    monkeypatch.setenv("KC_READER_PROJECTS", "site-project")
    monkeypatch.setenv("KC_READER_DESKTOP_PROJECTS", "private-project")

    async def run():
        async with create_connected_server_and_client_session(main.create_server(connector=connector)) as session:
            for scope in ("configured", "google"):
                result = await session.call_tool("list_reader_projects", {"connection": scope})
                assert not result.isError
                data = result.structuredContent
                assert data["source"] == "configured" and data["next_page_token"] == ""
                assert [row["project_id"] for row in data["projects"]] == ["site-project"]
            monkeypatch.delenv("KC_READER_PROJECTS")
            assert (await session.call_tool("list_reader_projects", {})).structuredContent["projects"] == []
            assert (await session.call_tool("list_reader_projects", {"page_token": "extra"})).isError
    asyncio.run(run())


def test_failed_discovery_preserves_manual_scope_and_distinguishes_configured_projects(monkeypatch):
    class NoAccess:
        async def get(self, *_args, **_kwargs):
            raise GoogleAPIError("cloudresourcemanager.googleapis.com", 403, "PERMISSION_DENIED", "private details")

    monkeypatch.delenv("KC_READER_DESKTOP_PROJECTS", raising=False)
    monkeypatch.delenv("KC_READER_PROJECTS", raising=False)
    page = asyncio.run(google_page(NoAccess(), ""))
    assert page["source"] == "unavailable" and not page["projects"]
    assert "enter a project ID" in page["discovery_note"] and "private details" not in page["discovery_note"]
    monkeypatch.setenv("KC_READER_PROJECTS", "saved-project")
    assert asyncio.run(google_page(NoAccess(), ""))["source"] == "configured"
    with pytest.raises(ValueError, match="Google denied"):
        asyncio.run(google_page(NoAccess(), "continuation"))


@pytest.mark.parametrize("reply", [
    {"nextPageToken": "current"}, {"nextPageToken": None}, {"projects": "bad"},
    {"projects": [{"projectId": "../foreign", "state": "ACTIVE"}]},
])
def test_malformed_project_page_is_not_published(reply):
    class Google:
        async def get(self, *_args, **_kwargs):
            return reply

    with pytest.raises(ValueError):
        asyncio.run(google_page(Google(), "current"))
