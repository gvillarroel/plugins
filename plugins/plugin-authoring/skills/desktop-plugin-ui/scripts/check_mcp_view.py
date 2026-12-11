#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Call a trusted installed MCP server's chosen tool and verify its linked HTML View over stdio."""

import argparse
import asyncio
import base64
import hashlib
import json
import math
from email.message import Message
from html.parser import HTMLParser
from pathlib import Path
import sys


MIME = "text/html;profile=mcp-app"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MODERN = "2026-07-28"
CLIENT = {"name": "check-mcp-view", "version": "1"}
CAPABILITIES = {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [MIME]}}}


def parse_message(text):
    """Reject ambiguous objects before invoking the tool or accepting its evidence."""
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON field {key!r}")
            result[key] = value
        return result

    def finite_number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("expected a finite JSON number")
        return value

    return json.loads(text, object_pairs_hook=unique_object, parse_float=finite_number,
                      parse_constant=finite_number)


class HTMLMarkup(HTMLParser):
    has_element = False

    def handle_starttag(self, tag, attrs):
        self.has_element = True


def inspect_resource(uri, contents):
    matches = [item for item in contents if item.get("uri") == uri]
    if len(matches) != 1:
        raise ValueError("resources/read must return one resource matching the declared URI")
    item = matches[0]
    mime = item.get("mimeType", "")
    header = Message()
    header["Content-Type"] = mime
    profiles = [value for key, value in header.get_params() if key.casefold() == "profile"]
    if header.get_content_type() != "text/html" or profiles != ["mcp-app"]:
        raise ValueError(f"expected {MIME}, received {mime!r}")
    if ("text" in item) == ("blob" in item):
        raise ValueError("expected exactly one HTML text or base64 blob")
    data = item["text"].encode("utf-8") if "text" in item else base64.b64decode(item["blob"], validate=True)
    parser = HTMLMarkup()
    parser.feed(data.decode("utf-8"))
    parser.close()
    if not parser.has_element:
        raise ValueError("resource contains no HTML elements")
    return {"resourceUri": uri, "mimeType": mime, "htmlBytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class Stdio:
    def __init__(self, process, protocol="legacy"):
        self.process = process
        self.sequence = 0
        self.protocol = protocol

    async def send(self, message):
        self.process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.sequence += 1
        if self.protocol == MODERN:
            params = {**params, "_meta": {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientInfo": CLIENT,
                "io.modelcontextprotocol/clientCapabilities": CAPABILITIES,
            }}
        await self.send({"id": self.sequence, "method": method, "params": params})
        while True:
            try:
                line = await self.process.stdout.readline()
            except asyncio.CancelledError:
                if self.protocol == MODERN:
                    await self.send({"method": "notifications/cancelled", "params": {"requestId": self.sequence}})
                raise
            if not line:
                raise ValueError(f"{method}: server closed stdout")
            response = parse_message(line)
            if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
                raise ValueError(f"{method}: invalid JSON-RPC response")
            if "method" in response:
                if "id" in response:
                    if self.protocol == MODERN:
                        raise ValueError(f"{method}: server requests are invalid on {MODERN} stdio")
                    reply = {"result": {}} if response["method"] == "ping" else {
                        "error": {"code": -32601, "message": "Unsupported client method"}
                    }
                    await self.send({"id": response["id"], **reply})
                continue
            if type(response.get("id")) is not int or response["id"] != self.sequence:
                raise ValueError(f"{method}: response ID does not match the request")
            if "error" in response:
                raise ValueError(f"{method}: {response['error']}")
            if not isinstance(response.get("result"), dict):
                raise ValueError(f"{method}: unexpected JSON-RPC response")
            kind = response["result"].get("resultType", "complete")
            if kind != "complete":
                raise ValueError(f"{method}: expected a complete result, got {kind!r}. No follow-up input sent.")
            return response["result"]


async def check(session, name, arguments):
    if session.protocol == MODERN:
        discovery = await session.request("server/discover", {})
        versions = discovery.get("supportedVersions")
        if not isinstance(versions, list) or MODERN not in versions:
            raise ValueError(f"server/discover did not advertise {MODERN}")
        capabilities = discovery.get("capabilities", {})
        if not all(isinstance(capabilities.get(key), dict) for key in ("tools", "resources")):
            raise ValueError("server/discover must advertise tools and resources for a linked view")
    else:
        initialized = await session.request("initialize", {
            "protocolVersion": PROTOCOLS[0], "clientInfo": CLIENT, "capabilities": CAPABILITIES,
        })
        if initialized.get("protocolVersion") not in PROTOCOLS:
            raise ValueError(f"unsupported negotiated protocol {initialized.get('protocolVersion')!r}")
        await session.send({"method": "notifications/initialized"})
    cursor = None
    seen = set()
    while True:
        page = await session.request("tools/list", {"cursor": cursor} if cursor else {})
        tool = next((entry for entry in page["tools"] if entry["name"] == name), None)
        if tool:
            break
        cursor = page.get("nextCursor")
        if cursor is None:
            raise ValueError(f"tools/list did not advertise {name!r}")
        if not isinstance(cursor, str) or not cursor:
            raise ValueError("tools/list returned an invalid pagination cursor")
        if cursor in seen:
            raise ValueError("tools/list repeated its pagination cursor")
        seen.add(cursor)
    if tool.get("annotations", {}).get("destructiveHint") is True:
        raise ValueError(f"{name} advertises destructive behavior. Choose a read-only view tool.")
    uri = tool.get("_meta", {}).get("ui", {}).get("resourceUri")
    if not isinstance(uri, str) or not uri.startswith("ui://") or not uri[5:].strip():
        raise ValueError(f"{name} needs a ui:// resource in _meta.ui.resourceUri")
    result = await session.request("tools/call", {"name": name, "arguments": arguments})
    if result.get("isError") or not isinstance(result.get("content"), list):
        raise ValueError(f"tools/call returned a failed or malformed result for {name!r}")
    resource = await session.request("resources/read", {"uri": uri})
    return {"evidence": "mcp-stdio", "tool": name, **inspect_resource(uri, resource["contents"])}


async def run(command, cwd, name, arguments, timeout, protocol="legacy"):
    process = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        limit=64 * 1024 * 1024,
    )
    try:
        return await asyncio.wait_for(check(Stdio(process, protocol), name, arguments), timeout)
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 2)
        except asyncio.TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", required=True, help="Exact name of the UI tool to call")
    parser.add_argument("--protocol", choices=("legacy", MODERN), default="legacy",
                        help="Use the legacy initialize handshake (default) or a pinned per-request revision")
    parser.add_argument("--arguments", default="{}", help="JSON object of fixture arguments")
    parser.add_argument("--cwd", type=Path, help="Working directory of the installed server")
    parser.add_argument("--timeout", type=float, default=30, help="Seconds for the entire MCP exchange")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- followed by the server executable and its arguments")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("supply a server command and a finite positive timeout")
    try:
        arguments = parse_message(args.arguments)
        if not isinstance(arguments, dict):
            raise ValueError("--arguments must be a JSON object")
        result = asyncio.run(run(command, args.cwd, args.tool, arguments, args.timeout, args.protocol))
        if args.protocol == MODERN:
            result["protocolVersion"] = MODERN
    except TimeoutError:
        parser.exit(1, f"MCP View check timed out after {args.timeout:g}s\n")
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        parser.exit(1, f"MCP View check failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
