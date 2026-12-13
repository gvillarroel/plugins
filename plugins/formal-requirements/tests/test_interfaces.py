"""Exercise public interfaces from outside the checkout, including an actual MCP handshake."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


def example(name):
    return json.loads((ROOT / "examples" / f"{name}.json").read_text(encoding="utf-8"))


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        # Use the active test interpreter so the suite also runs in offline CI.
        params = StdioServerParameters(command=sys.executable, args=["-E", str(ROOT / "server/main.py")],
                                       cwd=tempfile.gettempdir())
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            self.assertEqual({t.name for t in tools}, {
                "generate_requirements", "validate_requirements", "query_requirements",
                "find_violation_trace", "export_requirements",
            })
            self.assertTrue(all(t.annotations.readOnlyHint and not t.annotations.openWorldHint for t in tools))

            async def call(name, **arguments):
                result = await session.call_tool(name, arguments)
                self.assertFalse(result.isError, result.content)
                return result.structuredContent

            draft = example("draft")
            generated = (await call("generate_requirements", draft=draft))["spec"]
            self.assertEqual(generated["requirements"][0]["id"], "REQ-001")
            self.assertEqual(generated["requirements"][0]["source"], "Example policy A")
            self.assertEqual((await call("validate_requirements", spec=generated))["status"], "passed")
            conflict = await call("validate_requirements", spec=example("conflict"))
            self.assertCountEqual(conflict["conflict"], ["REQ-7", "REQ-8"])
            overlap = await call("validate_requirements", spec=example("overlap"))
            self.assertCountEqual(overlap["coverage"]["conflict"], ["R-1", "R-2"])
            self.assertGreater(overlap["coverage"]["inputs"]["remainingAttempts"], 0)
            model = example("review")
            query = {"expect": "entailed", "when": "hasEvidence", "expr": "verified"}
            answer = await call("query_requirements", spec=model, query=query)
            self.assertFalse(answer["counterexample"]["verified"])
            for target in ("smt2", "quint", "dafny"):
                self.assertTrue((await call("export_requirements", spec=model, target=target))["source"])
            bad = await session.call_tool("query_requirements", {
                "spec": model, "query": {"expect": "possible", "expr": "bad_name"}})
            self.assertTrue(bad.isError)
            self.assertEqual((await call("validate_requirements", spec=model))["status"], "passed")
            model["actions"][-1]["set"]["verified"] = "True"
            result = await call("find_violation_trace", spec=model, max_steps=3)
            self.assertEqual(result["violated"], ["REQ-1"])
            self.assertEqual([s["action"] for s in result["trace"][1:]],
                             ["start-review", "change-source", "finish-review"])


class PackagingTests(unittest.TestCase):
    def test_locked_mcp_launchers(self):
        import tomllib
        project = tomllib.loads((ROOT / "server/pyproject.toml").read_text(encoding="utf-8"))
        manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(project["project"]["version"], manifest["version"])
        for name, token in [("mcp.json", "${PLUGIN_ROOT}"), (".mcp.json", "${CLAUDE_PLUGIN_ROOT}")]:
            cfg = json.loads((ROOT / name).read_text(encoding="utf-8"))["mcpServers"][manifest["name"]]
            self.assertEqual(cfg["type"], "stdio")
            self.assertEqual(cfg["command"], "uv")
            args = [arg.replace(token, str(ROOT)) for arg in cfg["args"]]
            self.assertIn("--locked", args)
            self.assertEqual(Path(args[args.index("--project") + 1]), ROOT / "server")
            self.assertEqual(Path(args[-1]), ROOT / "server/main.py")
            self.assertTrue((ROOT / "server/uv.lock").is_file())


class CliTests(unittest.TestCase):
    def cli(self, *args, data="", code=0):
        result = subprocess.run([sys.executable, "-E", str(ROOT / "server/cli.py"), *args],
                                cwd=tempfile.gettempdir(), input=data, capture_output=True,
                                encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout if code != 2 else result.stderr

    def test_ci_codes_and_round_trip(self):
        draft = self.cli("generate", "-", data=json.dumps(example("draft")))
        self.assertEqual(json.loads(self.cli("validate", "-", data=draft))["status"], "passed")
        self.assertIn("conflict", self.cli("validate", "-", data=json.dumps(example("conflict")), code=1))
        self.assertIn("counterexample", self.cli("query", "-", "entailed", "retry", data=draft, code=1))
        self.assertIn("duplicate JSON key", self.cli("validate", "-", data='{"a":1,"a":2}', code=2))
        self.assertIn("properties", json.loads(self.cli("schema", "spec")))
        self.assertIn("initial", self.cli("export", "-", "quint", data=draft, code=2))

    def test_smt_replay(self):
        import z3
        for fixture, expected in [("review", z3.sat), ("conflict", z3.unsat)]:
            smt = self.cli("export", "-", "smt2", data=json.dumps(example(fixture)))
            solver = z3.Solver()
            solver.from_string(smt)
            self.assertEqual(solver.check(), expected)


if __name__ == "__main__":
    unittest.main()
