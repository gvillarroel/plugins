"""Read-only MCP client for an operator-configured Knowledge Catalog."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit

from anyio import BrokenResourceError, ClosedResourceError, EndOfStream
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CONNECTION_CLOSED


READ_TOOLS = frozenset({"list_domains", "open_domain", "review_domain_content",
                        "read_google_domain_content", "read_domain_document"})
SKILL = Path("skills/knowledge-catalog-curator")
READ_TIMEOUT = timedelta(minutes=4)


class ConfigurationError(RuntimeError):
    """A local operator must configure a compatible upstream."""


class UpstreamToolError(RuntimeError):
    """The upstream reported an error for a specific catalog read."""


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value):
        return ()
    return tuple(int(field) for field in value.split("."))


def plugin_candidates():
    """Discover installed host packages and the adjacent checkout for development."""
    override = os.environ.get("KC_READER_PLUGIN_ROOT")
    if override:
        path = Path(override).expanduser()
        if not path.is_absolute():
            raise ConfigurationError("KC_READER_PLUGIN_ROOT must be an absolute Semantic Curation plugin path.")
        return [path]

    host_roots = [
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
        Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"),
    ]
    installed = []
    for root in host_roots:
        cache = root / "plugins/cache"
        installed.extend(cache.glob("*/semantic-curation/*"))
    installed.sort(key=lambda path: version_tuple(path.name), reverse=True)
    return [*installed, Path(__file__).resolve().parents[2] / "semantic-curation"]


@lru_cache(maxsize=4)
def _check_bundle(runtime, manifest_digest):
    manifest_bytes = (runtime / "bundle.json").read_bytes()
    if hashlib.sha256(manifest_bytes).digest() != manifest_digest:
        raise ValueError("The catalog runtime changed during verification.")
    manifest = json.loads(manifest_bytes)
    files = manifest["files"]
    encoded = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    if (manifest["schema_version"] != 1 or version_tuple(manifest["version"]) < (0, 39, 0)
            or not isinstance(files, dict) or not files or hashlib.sha256(encoded).hexdigest() != manifest["sha256"]):
        raise ValueError("Unexpected bundle manifest.")
    actual = {}
    for path in runtime.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("Unexpected linked file in the runtime.")
        relative = path.relative_to(runtime)
        if any(part in {"__pycache__", ".pytest_cache", ".ruff_cache"} for part in relative.parts):
            continue
        if path.is_file() and relative.as_posix() != "bundle.json":
            with path.open("rb") as stream:
                actual[relative.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != files:
        raise ValueError("Unexpected catalog runtime contents.")


def local_parameters():
    uv = shutil.which("uv")
    if not uv:
        raise ConfigurationError("Install uv on the reader host to connect to the local catalog.")
    for plugin in plugin_candidates():
        try:
            metadata = json.loads((plugin / "plugin.json").read_bytes())
        except (OSError, ValueError):
            continue
        if (not isinstance(metadata, dict) or metadata.get("name") != "semantic-curation"
                or version_tuple(metadata.get("version")) < (1, 37, 0)):
            continue
        skill = plugin / SKILL
        runtime = skill / "assets/runtime"
        try:
            _check_bundle(runtime, hashlib.sha256((runtime / "bundle.json").read_bytes()).digest())
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ConfigurationError("The selected Semantic Curation runtime failed its bundle integrity check.") from exc
        env = {key: value for key, value in os.environ.items() if key.upper() not in {
            "KC_READER_MCP_TOKEN", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT",
        }}
        return StdioServerParameters(
            command=uv,
            args=["run", "--locked", "--isolated", "--no-dev", "--python", "3.12",
                  "--project", str(runtime), "python", "-I", "-m",
                  "knowledge_catalog.domain_server", "stdio"],
            env=env,
        )
    raise ConfigurationError(
        "Install Semantic Curation 1.37.0 or later, set KC_READER_PLUGIN_ROOT to its plugin directory, "
        "or configure an existing HTTPS catalog with KC_READER_MCP_URL."
    )


def hosted_settings():
    url = os.environ.get("KC_READER_MCP_URL")
    token = os.environ.get("KC_READER_MCP_TOKEN")
    if not url:
        if token:
            raise ConfigurationError("Set KC_READER_MCP_URL for the configured bearer credential.")
        return None
    try:
        parts = urlsplit(url)
        valid = (parts.scheme == "https" and parts.hostname and not parts.netloc.endswith(":")
                 and parts.username is None and parts.password is None and not parts.query and not parts.fragment
                 and not any(char.isspace() for char in url) and "\\" not in url)
        parts.port  # Validate the supplied port.
    except ValueError:
        valid = False
    if not valid:
        raise ConfigurationError("KC_READER_MCP_URL must be an absolute HTTPS endpoint without credentials, query or fragment.")
    if token and not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
        raise ConfigurationError("KC_READER_MCP_TOKEN is not a valid bearer credential.")
    return url, {"Authorization": "Bearer " + token} if token else {}


async def call_read(session, name, args):
    if name not in READ_TOOLS:
        raise ValueError("The reader supports only scoped catalog reads.")
    result = await session.call_tool(name, args)
    if result.isError:
        text = next((item.text for item in result.content if item.type == "text"), "Catalog read failed.")
        raise UpstreamToolError(text.removeprefix(f"Error executing tool {name}: "))
    data = result.structuredContent
    if not isinstance(data, dict):
        raise UpstreamToolError("The catalog returned an incompatible response. Connect Semantic Curation 1.37.0 or later.")
    return data


@asynccontextmanager
async def connect():
    """Open one authenticated upstream MCP session."""
    remote = hosted_settings()
    local = None if remote else await asyncio.to_thread(local_parameters)
    stack = AsyncExitStack()
    try:
        try:
            if remote:
                url, headers = remote
                http = await stack.enter_async_context(httpx.AsyncClient(
                    headers=headers, timeout=httpx.Timeout(READ_TIMEOUT.total_seconds(), connect=15),
                    follow_redirects=False,
                ))
                reader, writer, _ = await stack.enter_async_context(streamable_http_client(url, http_client=http))
            else:
                reader, writer = await stack.enter_async_context(stdio_client(local))
            session = await stack.enter_async_context(ClientSession(reader, writer, read_timeout_seconds=READ_TIMEOUT))
            response = await session.initialize()
        except Exception as exc:
            raise RuntimeError(
                "Could not connect to the configured Knowledge Catalog. Check the endpoint, credentials "
                "and catalog host logs." if remote else
                "Could not start the local Knowledge Catalog. Check the installed plugin and its host logs."
            ) from exc
        if response.serverInfo.name != "Knowledge Catalog Domains":
            raise ConfigurationError("The configured server is not the Knowledge Catalog Domains MCP.")

        async def call(name, args):
            return await call_read(session, name, args)

        yield call
    finally:
        await stack.aclose()


class _Connection:
    """The transport's owner enters and exits all MCP task groups in the same task."""

    def __init__(self, connector):
        self.ready = asyncio.Event()
        self.stop = asyncio.Event()
        self.call = None
        self.error = None
        self.task = asyncio.create_task(self._run(connector))

    async def _run(self, connector):
        try:
            async with connector() as call:
                self.call = call
                self.ready.set()
                await self.stop.wait()
        except Exception as exc:
            self.error = exc
        finally:
            self.ready.set()


@asynccontextmanager
async def shared_connection(connector):
    """Share a lazy upstream session in one host lifespan, never its query results."""
    current = None
    owners = set()
    closing = False

    async def read(name, args):
        nonlocal current
        for attempt in range(2):
            if closing:
                raise RuntimeError("The catalog reader is shutting down.")
            # There is no await between selection and assignment. Concurrent reads share startup.
            if current is None or current.task.done() or current.stop.is_set():
                current = _Connection(connector)
                owners.add(current.task)
                current.task.add_done_callback(owners.discard)
            connection = current
            await connection.ready.wait()
            if connection.error is not None:
                raise connection.error
            if connection.call is None:
                raise RuntimeError("The catalog connection closed during startup.")
            try:
                return await connection.call(name, args)
            except (BrokenResourceError, ClosedResourceError, EndOfStream, McpError) as exc:
                if isinstance(exc, McpError) and exc.error.code != CONNECTION_CLOSED:
                    raise
                connection.stop.set()
                if attempt:
                    raise

    try:
        yield read
    finally:
        closing = True
        if current is not None:
            if current.ready.is_set():
                current.stop.set()
            else:
                current.task.cancel()
                current.ready.set()
        if owners:
            await asyncio.gather(*owners, return_exceptions=True)
