"""Exercise the bundled probe against a real subprocess using newline-delimited JSON-RPC."""

import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest


CHECK = Path(__file__).with_name("check_mcp_view.py")
URI = "ui://fixture/map.html"
MIME = "text/html;profile=mcp-app"
HTML = "<!doctype html><title>Map</title><main>Área</main>"


def send(message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


def serve(mode):
    modern = mode.startswith("modern")
    for line in sys.stdin:
        message = json.loads(line)
        method = message["method"]
        params = message.get("params", {})
        if modern:
            meta = params.pop("_meta")
            assert meta["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
            assert meta["io.modelcontextprotocol/clientInfo"]["name"] == "check-mcp-view"
            caps = meta["io.modelcontextprotocol/clientCapabilities"]
            assert MIME in caps["extensions"]["io.modelcontextprotocol/ui"]["mimeTypes"]
            assert method not in ("initialize", "notifications/initialized")
        if method == "server/discover":
            assert modern and message["id"] == 1
            result = {"supportedVersions": ["2026-07-28"], "capabilities": {"tools": {}, "resources": {}}}
            if mode == "modern-version":
                result["supportedVersions"] = ["2025-11-25"]
            if mode == "modern-capabilities":
                del result["capabilities"]["resources"]
        elif method == "initialize":
            if mode == "boolean-id":
                send({"id": True, "result": {"protocolVersion": params["protocolVersion"]}})
                continue
            assert MIME in params["capabilities"]["extensions"]["io.modelcontextprotocol/ui"]["mimeTypes"]
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}, "resources": {}},
                      "serverInfo": {"name": "fixture", "version": "1"}}
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            if "cursor" not in params or mode == "loop":
                result = {"tools": [], "nextCursor": 2 if mode == "bad-cursor" else "second"}
            else:
                send({"method": "notifications/tools/list_changed"})
                if not modern or mode == "modern-ping":
                    send({"method": "ping", "id": 111})
                    assert json.loads(sys.stdin.readline()) == {"jsonrpc": "2.0", "id": 111, "result": {}}
                uri = "https://wrong.example" if mode == "external" else URI
                tool = {"name": "map", "inputSchema": {"type": "object"}, "_meta": {"ui": {"resourceUri": uri}}}
                if mode == "destructive":
                    tool["annotations"] = {"destructiveHint": True}
                result = {"tools": [] if mode == "missing" else [tool]}
        elif method == "tools/call":
            assert params == {"name": "map", "arguments": {"id": "west"}}
            if mode == "timeout":
                time.sleep(5)
            result = {"content": [], "isError": mode == "tool-error"}
        elif method == "resources/read":
            assert params["uri"] == URI
            if mode == "rpc-error":
                send({"id": message["id"], "error": {"code": -32602, "message": "resource unavailable"}})
                continue
            item = {"uri": URI, "mimeType": MIME, "text": HTML}
            if mode == "blob":
                del item["text"]
                item["blob"] = base64.b64encode(HTML.encode()).decode()
            elif mode == "bad-uri":
                item["uri"] = "ui://fixture/other"
            elif mode == "bad-mime":
                item["mimeType"] = "text/html"
            elif mode == "empty":
                item["text"] = "server loading"
            elif mode == "duplicate-profile":
                item["mimeType"] += ";profile=other"
            result = {"contents": [item]}
        else:
            raise AssertionError(method)
        if modern:
            result["resultType"] = "input_required" if mode == "modern-form" and method == "tools/call" else "complete"
        send({"id": message["id"], "result": result})


class ViewCheck(unittest.TestCase):
    def probe(self, mode, arguments='{"id":"west"}'):
        return subprocess.run([
            sys.executable, str(CHECK), "--tool", "map", "--arguments", arguments,
            *(["--protocol", "2026-07-28"] if mode.startswith("modern") else []),
            "--timeout", "0.6" if mode == "timeout" else "8", "--",
            sys.executable, str(Path(__file__).resolve()), "serve", mode,
        ], capture_output=True, text=True, timeout=18)

    def test_modern_discovery_and_metadata_on_every_request(self):
        outcome = self.probe("modern")
        self.assertEqual(outcome.returncode, 0, outcome.stderr)
        evidence = json.loads(outcome.stdout)
        self.assertEqual(evidence["protocolVersion"], "2026-07-28")
        self.assertEqual(evidence["sha256"], hashlib.sha256(HTML.encode()).hexdigest())

    def test_modern_incompatible_server_or_incomplete_result(self):
        for mode, clue in [("modern-version", "did not advertise"), ("modern-capabilities", "tools and resources"),
                           ("modern-ping", "server requests"), ("modern-form", "input_required")]:
            with self.subTest(mode=mode):
                outcome = self.probe(mode)
                self.assertEqual(outcome.returncode, 1)
                self.assertIn(clue, outcome.stderr)
                self.assertEqual(outcome.stdout, "")

    def test_page_two_tool_resource_and_blob(self):
        for mode in ("text", "blob"):
            with self.subTest(mode=mode):
                outcome = self.probe(mode)
                self.assertEqual(outcome.returncode, 0, outcome.stderr)
                self.assertEqual(json.loads(outcome.stdout), {
                    "evidence": "mcp-stdio", "tool": "map", "resourceUri": URI, "mimeType": MIME,
                    "htmlBytes": len(HTML.encode()), "sha256": hashlib.sha256(HTML.encode()).hexdigest(),
                })

    def test_discovery_tool_resource_and_timeout_failures(self):
        for mode, clue in [
            ("loop", "pagination cursor"), ("missing", "did not advertise"), ("external", "_meta.ui.resourceUri"),
            ("tool-error", "tools/call"), ("rpc-error", "resource unavailable"),
            ("bad-uri", "matching the declared URI"), ("bad-mime", MIME),
            ("boolean-id", "response ID"), ("bad-cursor", "pagination cursor"),
            ("destructive", "destructive"), ("duplicate-profile", MIME),
            ("empty", "no HTML elements"), ("timeout", "timed out"),
        ]:
            with self.subTest(mode=mode):
                outcome = self.probe(mode)
                self.assertNotEqual(outcome.returncode, 0)
                self.assertEqual(outcome.stdout.strip(), "")
                self.assertIn(clue, outcome.stderr)

    def test_invalid_arguments_fail_before_starting_server(self):
        for arguments in ('{"id":"east","id":"west"}', '{"nested":{"a":1,"a":2}}',
                          '{"id":NaN}', '{"id":1e999}'):
            with self.subTest(arguments=arguments):
                outcome = self.probe("text", arguments)
                self.assertEqual(outcome.returncode, 1)
                self.assertIn("JSON", outcome.stderr)
                self.assertNotIn("Traceback", outcome.stderr)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve(sys.argv[2])
    else:
        unittest.main()
