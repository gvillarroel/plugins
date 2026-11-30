# /// script
# requires-python = ">=3.12"
# dependencies = ["httpx>=0.28,<1", "mcp==1.30.0"]
# ///
"""Check a hosted Knowledge Catalog connector from a client machine."""

import argparse
import asyncio
import hashlib
import os
import re
import sys
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError


def public_endpoint(value):
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment or url.path != "/mcp"):
        raise ValueError("Use the connector's external HTTPS URL ending in /mcp.")
    return url


async def check_discovery(client, endpoint):
    url = public_endpoint(endpoint)
    metadata_url = url._replace(path="/.well-known/oauth-protected-resource/mcp").geturl()
    challenge = await client.post(endpoint)
    header = challenge.headers.get("www-authenticate", "")
    match = re.search(r'\bresource_metadata="([^"]+)"', header, re.IGNORECASE)
    if (challenge.status_code != 401 or not header.lower().startswith("bearer ")
            or not match or match[1] != metadata_url):
        raise ValueError(f"POST /mcp returned HTTP {challenge.status_code}. Expected HTTP 401 "
                         f"with a Bearer challenge pointing to {metadata_url}. Check the HTTPS proxy.")
    response = await client.get(metadata_url)
    response.raise_for_status()
    document = response.json()
    if not isinstance(document, dict):
        raise ValueError("The OAuth discovery route did not return a metadata object.")
    issuers = document.get("authorization_servers")
    scopes = document.get("scopes_supported", [])
    if document.get("resource") != endpoint or not isinstance(issuers, list) or not issuers or not all(
        isinstance(issuer, str) and urlsplit(issuer).scheme == "https" and urlsplit(issuer).hostname
        for issuer in issuers
    ):
        raise ValueError("OAuth resource metadata must advertise this exact endpoint and its HTTPS issuer.")
    entrypoints = {"catalog.read": "find_catalog_domains", "catalog.workspace": "list_domains"}
    for scope, tool in entrypoints.items():
        if scope in scopes:
            print(f"OAuth discovery passed. Resource {endpoint} | issuer {issuers[0]} | scope {scope}")
            return tool
    raise ValueError("The endpoint does not advertise a Knowledge Catalog OAuth scope.")


async def check_card(client, endpoint, entrypoint):
    async with streamable_http_client(endpoint, http_client=client) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            tool = tools.get(entrypoint)
            uri = ((tool.meta or {}).get("ui", {}) if tool else {}).get("resourceUri", "")
            if not uri.startswith("ui://"):
                raise ValueError(f"The {entrypoint} tool did not advertise an MCP App resource.")
            resource = (await session.read_resource(uri)).contents
            if len(resource) != 1 or resource[0].mimeType != "text/html;profile=mcp-app":
                raise ValueError(f"The {uri} resource did not return the MCP App HTML MIME type.")
            html = getattr(resource[0], "text", "")
            if "<script" not in html or "<!doctype html" not in html.lower():
                raise ValueError("The connector did not return the packaged HTML and script.")
            digest = hashlib.sha256(html.encode("utf-8")).hexdigest()
            print(f"Authenticated MCP App resource passed. Tool {entrypoint} | {uri} | HTML SHA-256 {digest}")


async def run(endpoint, authenticated):
    public_endpoint(endpoint)
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        entrypoint = await check_discovery(client, endpoint)
        if not authenticated:
            print("The card requires sign-in. To check its delivery, run again with --authenticated.")
            return
        token = os.environ.get("KC_CONNECTOR_ACCESS_TOKEN")
        if not token:
            raise ValueError("Set KC_CONNECTOR_ACCESS_TOKEN to an access token for this connector's audience.")
        client.headers["Authorization"] = "Bearer " + token
        await asyncio.wait_for(check_card(client, endpoint, entrypoint), timeout=40)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="Exact public HTTPS /mcp URL registered in the chat host.")
    parser.add_argument("--authenticated", action="store_true",
                        help="Use KC_CONNECTOR_ACCESS_TOKEN to read the UI resource from this endpoint.")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.endpoint, args.authenticated))
    except (ExceptionGroup, ValueError, httpx.HTTPError, TimeoutError, McpError) as error:
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        print(f"Connector check failed: {error or type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
