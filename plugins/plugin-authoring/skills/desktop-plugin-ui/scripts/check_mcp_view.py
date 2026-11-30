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
    if header.get_content_type() != "text/html" or header.get_param("profile") != "mcp-app":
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
    def __init__(self, process):
        self.process = process
        self.sequence = 0

    async def send(self, message):
        self.process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.sequence += 1
        await self.send({"id": self.sequence, "method": method, "params": params})
        while True:
            line = await self.process.stdout.readline()
            if not line:
                raise ValueError(f"{method}: server closed stdout")
            response = json.loads(line)
            if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
                raise ValueError(f"{method}: invalid JSON-RPC response")
            if "method" in response:
                if "id" in response:
                    reply = {"result": {}} if response["method"] == "ping" else {
                        "error": {"code": -32601, "message": "Unsupported client method"}
                    }
                    await self.send({"id": response["id"], **reply})
                continue
            if response.get("id") != self.sequence:
                raise ValueError(f"{method}: response ID does not match the request")
            if "error" in response:
                raise ValueError(f"{method}: {response['error']}")
            if not isinstance(response.get("result"), dict):
                raise ValueError(f"{method}: unexpected JSON-RPC response")
            return response["result"]


async def check(session, name, arguments):
    initialized = await session.request("initialize", {
        "protocolVersion": PROTOCOLS[0],
        "clientInfo": {"name": "check-mcp-view", "version": "1"},
        "capabilities": {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [MIME]}}},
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
        if not cursor:
            raise ValueError(f"tools/list did not advertise {name!r}")
        if cursor in seen:
            raise ValueError("tools/list repeated its pagination cursor")
        seen.add(cursor)
    uri = tool.get("_meta", {}).get("ui", {}).get("resourceUri")
    if not isinstance(uri, str) or not uri.startswith("ui://") or not uri[5:].strip():
        raise ValueError(f"{name} needs a ui:// resource in _meta.ui.resourceUri")
    result = await session.request("tools/call", {"name": name, "arguments": arguments})
    if result.get("isError") or not isinstance(result.get("content"), list):
        raise ValueError(f"tools/call returned a failed or malformed result for {name!r}")
    resource = await session.request("resources/read", {"uri": uri})
    return {"evidence": "mcp-stdio", "tool": name, **inspect_resource(uri, resource["contents"])}


async def run(command, cwd, name, arguments, timeout):
    process = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        limit=64 * 1024 * 1024,
    )
    try:
        return await asyncio.wait_for(check(Stdio(process), name, arguments), timeout)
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
    parser.add_argument("--arguments", default="{}", help="JSON object of fixture arguments")
    parser.add_argument("--cwd", type=Path, help="Working directory of the installed server")
    parser.add_argument("--timeout", type=float, default=30, help="Seconds for the entire MCP exchange")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- followed by the server executable and its arguments")
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("supply a server command and a finite positive timeout")
    try:
        arguments = json.loads(args.arguments)
        if not isinstance(arguments, dict):
            raise ValueError("--arguments must be a JSON object")
        result = asyncio.run(run(command, args.cwd, args.tool, arguments, args.timeout))
    except TimeoutError:
        parser.exit(1, f"MCP View check timed out after {args.timeout:g}s\n")
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        parser.exit(1, f"MCP View check failed: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
