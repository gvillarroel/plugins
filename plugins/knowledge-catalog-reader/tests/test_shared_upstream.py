"""Session ownership, freshness and recovery through a reusable read-only catalog connection."""

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from anyio import BrokenResourceError
from mcp import StdioServerParameters
from mcp.shared.memory import create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import main
import upstream


class SharedConnection(unittest.IsolatedAsyncioTestCase):
    async def test_one_concurrent_start_fresh_results_and_independent_cancellation(self):
        started, slow, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        opens, closes = [], []
        answer = "first"

        @asynccontextmanager
        async def connector():
            opens.append(1)
            started.set()
            await release.wait()

            async def call(name, args):
                if args.get("slow"):
                    slow.set()
                    await asyncio.Event().wait()
                return answer

            try:
                yield call
            finally:
                closes.append(1)

        async with upstream.shared_connection(connector) as read:
            cancelled = asyncio.create_task(read("list_domains", {}))
            await started.wait()
            others = [asyncio.create_task(read("list_domains", {})) for _ in range(3)]
            cancelled.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await cancelled
            release.set()
            self.assertEqual(await asyncio.gather(*others), ["first"] * 3)
            blocked = asyncio.create_task(read("list_domains", {"slow": True}))
            await slow.wait()
            answer = "current"
            self.assertEqual(await asyncio.wait_for(read("list_domains", {}), 2), "current")
            blocked.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await blocked
            self.assertEqual(await read("list_domains", {}), "current")
        self.assertEqual((len(opens), len(closes)), (1, 1))

    async def test_initial_failure_does_not_prevent_discovery_or_later_recovery(self):
        opens = []

        @asynccontextmanager
        async def connector():
            opens.append(1)
            if len(opens) == 1:
                raise upstream.ConfigurationError("Set the catalog endpoint.")
            async def call(name, args):
                return {"domains": []}
            yield call

        with patch.object(main, "connect", connector):
            async with create_connected_server_and_client_session(main.create_server()) as client:
                self.assertIn("find_catalog_domains", {tool.name for tool in (await client.list_tools()).tools})
                self.assertFalse(opens)
                first = await client.call_tool("find_catalog_domains", {})
                self.assertTrue(first.isError)
                self.assertIn("Set the catalog endpoint.", first.content[0].text)
                second = await client.call_tool("find_catalog_domains", {})
                self.assertEqual(second.structuredContent["domains"], [])
            self.assertEqual(len(opens), 2)

    async def test_repeated_transport_failure_is_bounded_and_tool_errors_are_not_retried(self):
        opens, closes = [], []
        @asynccontextmanager
        async def connector():
            opens.append(1)
            async def call(name, args):
                if args.get("denied"):
                    raise upstream.UpstreamToolError("Permission denied.")
                raise BrokenResourceError
            try:
                yield call
            finally:
                closes.append(1)

        async with upstream.shared_connection(connector) as read:
            with self.assertRaisesRegex(upstream.UpstreamToolError, "Permission denied"):
                await read("list_domains", {"denied": True})
            self.assertEqual(len(opens), 1)
            with self.assertRaises(BrokenResourceError):
                await read("list_domains", {})
        self.assertEqual((len(opens), len(closes)), (2, 2))

    async def test_shutdown_during_startup_closes_resources_and_wakes_waiters(self):
        started, stopped = asyncio.Event(), asyncio.Event()

        @asynccontextmanager
        async def connector():
            try:
                started.set()
                await asyncio.Event().wait()
                yield None
            finally:
                stopped.set()

        async with upstream.shared_connection(connector) as read:
            waiting = asyncio.create_task(read("list_domains", {}))
            await started.wait()
        with self.assertRaisesRegex(RuntimeError, "closed during startup"):
            await asyncio.wait_for(waiting, 1)
        self.assertTrue(stopped.is_set())

    async def test_real_stdio_child_recovers_from_mid_read_exit_and_exits_with_host(self):
        script = """
import atexit, os, sys
from pathlib import Path
from mcp.server.fastmcp import FastMCP
path = Path(sys.argv[1])
pid = str(os.getpid())
with (path / "starts").open("a") as file:
    print(pid, file=file)
atexit.register(lambda: (path / "closed").write_text(pid))
server = FastMCP("Knowledge Catalog Domains")
@server.tool()
def list_domains() -> dict[str, list]:
    if not (path / "dropped").exists():
        (path / "dropped").write_text(pid)
        os._exit(0)
    return {"domains": [{"id": pid}]}
server.run("stdio")
"""
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture = root / "catalog.py"
            fixture.write_text(script, encoding="utf8")
            params = StdioServerParameters(command=sys.executable, args=["-I", str(fixture), tmp])
            with patch.object(upstream, "local_parameters", return_value=params), patch.dict(
                os.environ, {"KC_READER_MCP_URL": "", "KC_READER_MCP_TOKEN": ""}
            ):
                async with upstream.shared_connection(upstream.connect) as read:
                    result = await asyncio.wait_for(read("list_domains", {}), 20)
                    self.assertEqual(await read("list_domains", {}), result)
            pids = (root / "starts").read_text().splitlines()
            self.assertEqual(len(pids), 2)
            self.assertEqual((root / "dropped").read_text(), pids[0])
            self.assertEqual(result["domains"][0]["id"], pids[1])
            self.assertEqual((root / "closed").read_text(), pids[1])
