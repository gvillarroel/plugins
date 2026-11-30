"""Distinguish unavailable hosted reads from an empty local catalog."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import httpx
from mcp.server.fastmcp import FastMCP
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import upstream


@asynccontextmanager
async def hosted(phase, replies, *, stateful=False, server_name="Knowledge Catalog Domains", tools=True):
    server = FastMCP(server_name, stateless_http=not stateful, json_response=True, host="catalog.example")
    if tools:
        @server.tool()
        def list_domains() -> dict[str, list]:
            return {"domains": [{"id": "remote"}]}

        @server.tool()
        def list_catalog_projects(discover: bool, page_token: str) -> dict[str, list]:
            assert discover is False and page_token == ""
            return {"projects": [{"project_id": "remote-project", "display_name": "Configured", "write_enabled": True}]}

    app = httpx.ASGITransport(app=server.streamable_http_app())
    methods, remaining = [], list(replies)

    async def request(req):
        assert req.headers.get("authorization") == "Bearer reader-test-value"
        method = json.loads(await req.aread())["method"] if req.method == "POST" else req.method
        methods.append(method)
        if method == phase and remaining:
            reply = remaining.pop(0)
            if reply == "disconnect":
                raise httpx.ReadError("Service disconnected")
            if reply == "html":
                return httpx.Response(200, headers={"Content-Type": "text/html"}, text="Sign in")
            return httpx.Response(reply, headers={"Retry-After": "7"}, text="Upstream private detail")
        if method == "GET":
            return httpx.Response(405)  # Optional notification stream.
        return await app.handle_async_request(req)

    client = httpx.AsyncClient
    env = {"KC_READER_MCP_URL": "https://catalog.example/mcp", "KC_READER_MCP_TOKEN": "reader-test-value"}
    with patch.dict(os.environ, env), patch.object(upstream, "local_parameters", side_effect=AssertionError), \
         patch.object(upstream.httpx, "AsyncClient", side_effect=lambda **kw: client(**kw, transport=httpx.MockTransport(request))):
        async with server.session_manager.run(), upstream.shared_connection(upstream.connect) as read:
            yield read, methods


@pytest.mark.parametrize("phase", ["initialize", "tools/call"])
@pytest.mark.parametrize(("status", "hint"), [(401, "KC_READER_MCP_TOKEN"), (403, "scope"), (404, "KC_READER_MCP_URL"),
                                               (429, "7 seconds"), (503, "7 seconds")])
def test_http_failures_keep_status_and_do_not_retry_denied_or_rate_limited_requests(phase, status, hint):
    async def run():
        async with hosted(phase, [status]) as (read, methods):
            with pytest.raises(upstream.ConfigurationError) as error:
                await asyncio.wait_for(read("list_domains", {}), 4)
            text = str(error.value)
            assert f"HTTP {status}" in text and hint in text
            assert "reader-test-value" not in text and "Upstream private detail" not in text
            assert methods.count(phase) == 1
            # The caller can retry explicitly when the service is ready.
            assert (await read("list_domains", {}))["domains"] == [{"id": "remote"}]
    asyncio.run(run())


@pytest.mark.parametrize(("phase", "reply", "stateful", "starts"), [
    ("initialize", "disconnect", False, 2), ("tools/call", "disconnect", False, 2),
    ("tools/call", 404, True, 2), ("GET", "disconnect", True, 1),
])
def test_interrupted_read_recovers_once_and_an_optional_get_preserves_post_reads(phase, reply, stateful, starts):
    async def run():
        async with hosted(phase, [reply], stateful=stateful) as (read, methods):
            assert (await asyncio.wait_for(read("list_domains", {}), 4))["domains"] == [{"id": "remote"}]
            assert phase in methods and methods.count("initialize") == starts
    asyncio.run(run())


def test_wrong_endpoint_and_missing_tool_explain_how_to_correct_the_configuration():
    async def run():
        for opts, hint in [({"phase": "initialize", "replies": ["html"]}, "KC_READER_MCP_URL"),
                           ({"phase": "", "replies": [], "server_name": "Other"}, "Knowledge Catalog Domains"),
                           ({"phase": "", "replies": [], "tools": False}, "list_domains")]:
            async with hosted(**opts) as (read, _):
                with pytest.raises(upstream.ConfigurationError, match=hint):
                    await asyncio.wait_for(read("list_domains", {}), 4)
    asyncio.run(run())


def test_configured_remote_picker_uses_only_upstream_config_and_drops_extra_fields():
    async def run():
        async with hosted("", []) as (read, methods):
            result = await read("list_catalog_projects", {"page_token": ""})
            assert result["source"] == "configured"
            assert result["projects"] == [{"project_id": "remote-project", "display_name": "Configured"}]
            with pytest.raises(ValueError, match="single page"):
                await read("list_catalog_projects", {"page_token": "other-connection-token"})
            assert methods.count("tools/call") == 1
    asyncio.run(run())
