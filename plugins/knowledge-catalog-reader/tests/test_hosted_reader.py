"""Verify the single-operator connector with a real MCP client and temporary signing keys."""

import asyncio
from contextlib import contextmanager
from datetime import timedelta
import os
from pathlib import Path
import socket
import sys
import threading
import time

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIClient
from hosted_reader import SCOPE, create_hosted_server, oauth_settings


ENV = {"KC_OAUTH_SUBJECT": "fixture-operator", "KC_OAUTH_ISSUER": "https://issuer.example.test/",
       "KC_OAUTH_RESOURCE": "https://reader.example.test/mcp", "KC_OAUTH_JWKS_URL": "https://issuer.example.test/keys"}


@pytest.fixture
def signed_token(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda self: {"keys": [{**jwk, "kid": "fixture", "use": "sig"}]})

    def issue(**overrides):
        claims = {"iss": ENV["KC_OAUTH_ISSUER"], "aud": ENV["KC_OAUTH_RESOURCE"], "sub": ENV["KC_OAUTH_SUBJECT"],
                  "client_id": "fixture-chat", "scope": SCOPE, "exp": int(time.time()) + 120, **overrides}
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "fixture"})
    return issue


@contextmanager
def loopback(env=None):
    app = create_hosted_server(env or ENV).streamable_http_app()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        service = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not service.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    pytest.fail("The loopback MCP server did not start.")
                time.sleep(0.01)
            yield url
        finally:
            service.should_exit = True
            thread.join(10)


@pytest.mark.parametrize(("name", "value"), [
    ("KC_OAUTH_SUBJECT", ""), ("KC_OAUTH_RESOURCE", "https://reader.example.test/other"),
    ("KC_OAUTH_JWKS_URL", "http://issuer.example.test/keys"),
    ("KC_OAUTH_ISSUER", "https://user@issuer.example.test/"),
])
def test_missing_or_invalid_host_settings(name, value):
    with pytest.raises(ValueError):
        oauth_settings({**ENV, name: value})


def test_hosted_oauth_challenge_and_operator_scope(signed_token):
    async def checks(address):
        async with httpx.AsyncClient(base_url=address, headers={"Host": "reader.example.test"}, trust_env=False) as client:
            response = await client.post("/mcp")
            assert response.status_code == 401
            assert 'resource_metadata="https://reader.example.test/.well-known/oauth-protected-resource/mcp"' in response.headers["www-authenticate"]
            metadata = (await client.get("/.well-known/oauth-protected-resource/mcp")).json()
            assert (metadata["resource"], metadata["authorization_servers"], metadata["scopes_supported"]) == (
                ENV["KC_OAUTH_RESOURCE"], [ENV["KC_OAUTH_ISSUER"]], [SCOPE])
            for claims in ({"sub": "another-operator"}, {"aud": "another-resource"}, {"iss": "another-issuer"},
                           {"exp": 100}, {"client_id": None}):
                result = await client.post("/mcp", headers={"Authorization": "Bearer " + signed_token(**claims)})
                assert result.status_code == 401
            response = await client.post("/mcp", headers={"Authorization": "Bearer " + signed_token(scope="catalog.workspace")})
            assert response.status_code == 403
    with loopback() as address:
        asyncio.run(checks(address))


@pytest.mark.parametrize("issuer", ["https://issuer.example.test", "https://issuer.example.test/",
                                    "https://issuer.example.test/realms/reader"])
def test_oauth_discovery_and_valid_token_use_identical_issuer(signed_token, issuer):
    async def check(address):
        headers = {"Host": "reader.example.test", "Authorization": "Bearer " + signed_token(iss=issuer)}
        async with httpx.AsyncClient(headers=headers, trust_env=False) as http:
            metadata = await http.get(address + "/.well-known/oauth-protected-resource/mcp")
            assert metadata.json()["authorization_servers"] == [issuer]
            async with streamable_http_client(address + "/mcp", http_client=http) as (r, w, _):
                async with ClientSession(r, w) as session:
                    init = await session.initialize()
                    assert "openai/settings" not in init.capabilities.extensions
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                    assert "find_catalog_domains" in tools
                    assert "update_catalog_reader_settings" not in tools
                    home = tools["open_catalog_reader"]
                    assert home.meta["openai/ui"]["entrypoints"] == [{"type": "global"}, {"type": "thread"}]
                    assert (await session.call_tool(home.name, {})).structuredContent["scope"] == {}

    with loopback({**ENV, "KC_OAUTH_ISSUER": issuer}) as address:
        asyncio.run(check(address))


async def read_directory(address, token, project, location, published_id=None):
    headers = {"Host": "reader.example.test", "Authorization": "Bearer " + token}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=120) as http:
        async with streamable_http_client(address + "/mcp", http_client=http) as (r, w, _):
            async with ClientSession(r, w, read_timeout_seconds=timedelta(seconds=120)) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                for tool in tools:
                    assert tool.annotations.readOnlyHint
                    assert tool.meta["securitySchemes"] == [{"type": "oauth2", "scopes": [SCOPE]}]
                current_uri = next(t for t in tools if t.name == "open_catalog_reader").meta["ui"]["resourceUri"]
                card = next(r for r in (await session.list_resources()).resources if str(r.uri) == current_uri)
                assert card.mimeType == "text/html;profile=mcp-app"
                content, = (await session.read_resource(card.uri)).contents
                assert "<script>" in content.text
                result = await session.call_tool("find_catalog_domains", {
                    "project": project, "location": location, "query": published_id or ""})
                assert not result.isError, result.content
                page = result.structuredContent
                if published_id:
                    row, = [row for row in page["domains"] if row["id"] == published_id and row.get("state") != "native_domain"]
                    consumption = await session.call_tool("get_domain_consumption", {
                        "reference": row["reference"], "revision": row["revision"], "origin": "google", "limit": 1})
                    assert not consumption.isError, consumption.content
                    data = consumption.structuredContent
                    assert data["origin"] == "google_snapshot" and data["domain"]["reference"] == row["reference"]
                    assert data["revision"] == row["revision"] and data["filters"]["status"] == "approved"
                return page


def test_chat_token_stays_at_reader_and_gcloud_profile_serves_the_catalog(monkeypatch, signed_token):
    # Only the host's CLI and Google HTTPS responses are substituted. Exercise the actual HTTP
    # server, reader tools, catalog discovery and outgoing Google authorization headers.
    project, location, google_calls = "fixture-project", "us-central1", set()
    restricted = "restricted-project"
    async def cli(*args):
        assert args == ("auth", "print-access-token")
        return "test-host-gcloud-credential"

    def google(request):
        google_calls.add((request.url.host, request.headers["Authorization"]))
        if f"/projects/{restricted}" in request.url.path:
            return httpx.Response(403, json={"error": {"status": "PERMISSION_DENIED", "message": "IAM denied."}})
        if request.url.host == "cloudresourcemanager.googleapis.com":
            return httpx.Response(200, json={"state": "ACTIVE", "projectId": project, "name": "projects/123456789"})
        assert request.url.host in ("bigquery.googleapis.com", "dataplex.googleapis.com")
        if request.url.path.endswith("/dataDomains"):
            name = f"projects/{project}/locations/{location}/dataDomains/research"
            return httpx.Response(200, json={"dataDomains": [{"name": name, "uid": "research-uid", "displayName": "Research"}]})
        return httpx.Response(200, json={})

    async def run(address):
        original = GoogleAPIClient.__init__
        async with httpx.AsyncClient(transport=httpx.MockTransport(google)) as outgoing:
            monkeypatch.setattr(GoogleAPIClient, "__init__", lambda client, http: original(client, outgoing, cli=cli))
            token = signed_token(client_id=None, azp="fixture-chat")
            return await asyncio.gather(read_directory(address, token, project, location),
                                        read_directory(address, token, restricted, location))
    monkeypatch.setenv("KC_READER_BACKEND", "catalog")
    monkeypatch.setenv("KC_READER_MCP_URL", "https://unused.example.test/mcp")
    with loopback() as address:
        page, denied = asyncio.run(run(address))
    assert page["backend"] == "gcloud" and page["complete"]
    domain, = page["domains"]
    assert (domain["project"], domain["location"], domain["id"]) == (project, location, "research")
    assert denied["domains"] == [] and not denied["complete"] and denied["diagnostics"]
    assert all(issue["project"] == restricted and issue["status"] == 403 for issue in denied["diagnostics"])
    assert google_calls == {(host, "Bearer test-host-gcloud-credential") for host in (
        "cloudresourcemanager.googleapis.com", "bigquery.googleapis.com", "dataplex.googleapis.com")}


@pytest.mark.skipif(not os.getenv("KC_READER_LIVE_GOOGLE_TEST_PROJECT"), reason="Requires an operator's Google profile.")
def test_live_hosted_google_directory(signed_token):
    project = os.environ["KC_READER_LIVE_GOOGLE_TEST_PROJECT"]
    location = os.environ.get("KC_READER_LIVE_GOOGLE_TEST_LOCATION", "us-central1")
    with loopback() as address:
        page = asyncio.run(read_directory(address, signed_token(), project, location, os.getenv("KC_READER_LIVE_GOOGLE_TEST_DOMAIN")))
    assert page["backend"] == "gcloud" and page["complete"] and page["domains"], page.get("diagnostics")
    assert all(row["project"] == project and row["location"] == location for row in page["domains"])
