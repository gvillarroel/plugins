"""Verify the reader only issues catalog reads and keeps the upstream credential on its origin."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import httpx
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import upstream


class LocalConfiguration(unittest.TestCase):
    def test_missing_runtime_explains_the_supported_connection_choices(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"KC_READER_PLUGIN_ROOT": directory}):
            with self.assertRaisesRegex(upstream.ConfigurationError, "KC_READER_MCP_URL"):
                upstream.local_parameters()

    def test_relative_override_is_not_resolved_against_client_working_directory(self):
        with patch.dict(os.environ, {"KC_READER_PLUGIN_ROOT": "../a-plugin"}):
            with self.assertRaisesRegex(upstream.ConfigurationError, "absolute"):
                upstream.plugin_candidates()

    def test_bundle_verification_fails_before_launching_modified_runtime(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"KC_READER_PLUGIN_ROOT": directory}):
            plugin = Path(directory)
            (plugin / "plugin.json").write_text('{"name":"semantic-curation","version":"1.37.0"}', encoding="utf8")
            with self.assertRaisesRegex(upstream.ConfigurationError, "integrity"):
                upstream.local_parameters()

    def test_optional_remote_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(upstream.hosted_settings())
        with patch.dict(os.environ, {"KC_READER_MCP_TOKEN": "test-value"}, clear=True):
            with self.assertRaisesRegex(upstream.ConfigurationError, "KC_READER_MCP_URL"):
                upstream.hosted_settings()

    def test_malformed_url_or_token_never_appears_in_errors(self):
        for endpoint in ["http://host/mcp", "https://user@test/mcp", "https://test/mcp?token=secret",
                         "https://test:/mcp", "https://test/mcp#topic", "https://test:bad/mcp"]:
            with self.subTest(endpoint=endpoint), patch.dict(os.environ, {"KC_READER_MCP_URL": endpoint}, clear=True):
                with self.assertRaises(upstream.ConfigurationError) as error:
                    upstream.hosted_settings()
                self.assertNotIn(endpoint, str(error.exception))
        with patch.dict(os.environ, {"KC_READER_MCP_URL": "https://test/mcp", "KC_READER_MCP_TOKEN": "x\nsecret"}):
            with self.assertRaisesRegex(upstream.ConfigurationError, "bearer credential"):
                upstream.hosted_settings()


class ClientBehavior(unittest.IsolatedAsyncioTestCase):
    async def test_open_and_switch_project_commands_select_only_the_requested_scope_offline(self):
        import main

        @asynccontextmanager
        async def never_connect():
            raise AssertionError("Opening the project selector must work before authentication")
            yield

        async with create_connected_server_and_client_session(main.create_server(connector=never_connect)) as client:
            prompts = {p.name: p for p in (await client.list_prompts()).prompts}
            self.assertTrue({"catalog-open", "catalog-project"} <= prompts.keys())
            opened = await client.get_prompt("catalog-open", {})
            self.assertIn("open_catalog_reader with {}", opened.messages[0].content.text)
            scope = {"project": "catalog-west", "location": "us-west1"}
            changed = await client.get_prompt("catalog-project", scope)
            self.assertIn('"project": "catalog-west"', changed.messages[0].content.text)
            self.assertIn('"location": "us-west1"', changed.messages[0].content.text)
            self.assertIn("navigate_reader_view", changed.messages[0].content.text)
            choices = await client.get_prompt("catalog-project", {})
            self.assertIn('"view": "projects"', choices.messages[0].content.text)
            glossary = await client.get_prompt("catalog-view", {"view": "glossary", "status": "pending"})
            self.assertIn('"kind": "glossary"', glossary.messages[0].content.text)
            self.assertIn('"status": "pending"', glossary.messages[0].content.text)
            self.assertIn("inspect_reader_view", glossary.messages[0].content.text)
            self.assertIn("get_domain_consumption", glossary.messages[0].content.text)
            for selected in (scope, {"project": "catalog-east"}):
                home = await client.call_tool("open_catalog_reader", selected)
                self.assertFalse(home.isError)
                self.assertEqual(home.structuredContent["scope"], selected)
                self.assertEqual(home.structuredContent["preferred_connection"], "google")
            invalid = await client.call_tool("open_catalog_reader", {"project": "../catalog-east"})
            self.assertTrue(invalid.isError)

    async def test_explicit_google_route_keeps_a_fresh_local_catalog_separate(self):
        import main

        calls = []

        @asynccontextmanager
        async def connect(mode=None):
            async def read(name, args):
                calls.append((mode, name, args))
                return {"domains": []}
            yield read

        with patch.object(main, "connect", connect):
            async with create_connected_server_and_client_session(main.create_server()) as client:
                home = await client.call_tool("open_catalog_reader", {})
                self.assertEqual(home.structuredContent["state"], "reader_home")
                self.assertEqual(calls, [])
                scope = {"project": "catalog-west", "location": "us-west1"}
                await client.call_tool("find_catalog_domains", scope)
                result = await client.call_tool("find_catalog_domains", {**scope, "connection": "google"})
                self.assertEqual(result.structuredContent["connection"], "google")
                self.assertEqual(calls, [(mode, "list_domains", {"project": "catalog-west", "_reader_location": "us-west1"})
                                         for mode in (None, "gcloud")])

    async def test_host_gets_structured_lookup_results(self):
        import main

        @asynccontextmanager
        async def scoped_connection():
            yield AsyncMock(return_value={"domains": []})

        with patch.object(main, "connect", scoped_connection):
            async with create_connected_server_and_client_session(main.create_server()) as client:
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                for tool in ("find_catalog_domains", "get_domain_consumption"):
                    self.assertEqual(tools[tool].outputSchema["type"], "object")
                result = await client.call_tool("find_catalog_domains", {"query": "missing"})
                self.assertEqual(result.structuredContent["domains"], [])

    async def test_mutation_never_reaches_upstream(self):
        session = AsyncMock()
        with self.assertRaisesRegex(ValueError, "reads"):
            await upstream.call_read(session, "domain_action", {})
        session.call_tool.assert_not_awaited()

    async def test_error_remains_distinguishable_from_absent_publication(self):
        session = AsyncMock()
        message = "Permission denied for this project."
        session.call_tool.return_value = CallToolResult(
            isError=True, content=[TextContent(type="text", text="Error executing tool read_google_domain_content: " + message)],
        )
        with self.assertRaises(upstream.UpstreamToolError) as error:
            await upstream.call_read(session, "read_google_domain_content", {"domain_id": "a"})
        self.assertEqual(str(error.exception), message)

    async def test_incompatible_response_is_not_returned_as_empty(self):
        session = AsyncMock()
        session.call_tool.return_value = CallToolResult(content=[])
        with self.assertRaisesRegex(upstream.UpstreamToolError, "incompatible"):
            await upstream.call_read(session, "list_domains", {})

    async def test_remote_connection_does_not_forward_bearer_to_redirect(self):
        destinations = []

        def handler(request):
            destinations.append((request.url.host, request.headers.get("Authorization")))
            return httpx.Response(307, headers={"Location": "https://elsewhere.example/mcp"})

        client = httpx.AsyncClient
        with patch.dict(os.environ, {"KC_READER_MCP_URL": "https://catalog.example/mcp", "KC_READER_MCP_TOKEN": "test-token"}):
            with patch.object(upstream.httpx, "AsyncClient", side_effect=lambda **kw: client(
                **kw, transport=httpx.MockTransport(handler)
            )):
                with self.assertRaises(Exception):
                    async with upstream.connect():
                        self.fail("A redirection to another origin cannot initialize a catalog.")
        self.assertEqual(destinations, [("catalog.example", "Bearer test-token")])

    async def test_authenticated_hosted_mcp_can_be_read(self):
        test_server = FastMCP("Knowledge Catalog Domains", stateless_http=True, json_response=True, host="catalog.example")

        @test_server.tool()
        def list_domains() -> dict[str, list]:
            return {"domains": [{"id": "remote-example"}]}

        app = test_server.streamable_http_app()
        seen = []
        async def guarded(scope, receive, send):
            headers = dict(scope["headers"])
            seen.append(headers.get(b"authorization"))
            await app(scope, receive, send)

        client = httpx.AsyncClient
        with patch.dict(os.environ, {"KC_READER_MCP_URL": "https://catalog.example/mcp", "KC_READER_MCP_TOKEN": "test-token",
                                     "KC_READER_DESKTOP_GCLOUD": "false"}):
            with patch.object(upstream.httpx, "AsyncClient", side_effect=lambda **kw: client(
                **kw, transport=httpx.ASGITransport(app=guarded)
            )):
                async with test_server.session_manager.run(), upstream.connect() as read:
                    self.assertEqual(await read("list_domains", {}), {"domains": [{"id": "remote-example"}]})
        self.assertTrue(seen)
        self.assertEqual(set(seen), {b"Bearer test-token"})
