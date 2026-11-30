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
    for line in sys.stdin:
        message = json.loads(line)
        method = message["method"]
        params = message.get("params", {})
        if method == "initialize":
            assert MIME in params["capabilities"]["extensions"]["io.modelcontextprotocol/ui"]["mimeTypes"]
            result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}, "resources": {}},
                      "serverInfo": {"name": "fixture", "version": "1"}}
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            if "cursor" not in params or mode == "loop":
                result = {"tools": [], "nextCursor": "second"}
            else:
                send({"method": "notifications/tools/list_changed"})
                send({"method": "ping", "id": 111})
                assert json.loads(sys.stdin.readline()) == {"jsonrpc": "2.0", "id": 111, "result": {}}
                uri = "https://wrong.example" if mode == "external" else URI
                tool = {"name": "map", "inputSchema": {"type": "object"}, "_meta": {"ui": {"resourceUri": uri}}}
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
            result = {"contents": [item]}
        else:
            raise AssertionError(method)
        send({"id": message["id"], "result": result})


class ViewCheck(unittest.TestCase):
    def probe(self, mode):
        return subprocess.run([
            sys.executable, str(CHECK), "--tool", "map", "--arguments", '{"id":"west"}',
            "--timeout", "0.6" if mode == "timeout" else "8", "--",
            sys.executable, str(Path(__file__).resolve()), "serve", mode,
        ], capture_output=True, text=True, timeout=18)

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
            ("empty", "no HTML elements"), ("timeout", "timed out"),
        ]:
            with self.subTest(mode=mode):
                outcome = self.probe(mode)
                self.assertNotEqual(outcome.returncode, 0)
                self.assertEqual(outcome.stdout.strip(), "")
                self.assertIn(clue, outcome.stderr)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve(sys.argv[2])
    else:
        unittest.main()
