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


READ_TOOLS = frozenset({"list_domains", "list_catalog_projects", "open_domain", "review_domain_content",
                        "read_google_domain_content", "read_domain_document"})
SKILL = Path("skills/knowledge-catalog-curator")
READ_TIMEOUT = timedelta(minutes=4)


class ConfigurationError(RuntimeError):
    """A local operator must configure a compatible upstream."""


class LocalCatalogMissing(ConfigurationError):
    """No local curator installation was selected or discovered."""


class UpstreamToolError(RuntimeError):
    """The upstream reported an error for a specific catalog read."""


class RemoteReadInterrupted(RuntimeError):
    """A fresh MCP session may complete this interrupted, read-only request."""


def _remote_error(exc, initialized):
    """Unwrap the MCP transport's task group without exposing response bodies or URLs."""
    if isinstance(exc, BaseExceptionGroup):
        return next((issue for member in exc.exceptions if (issue := _remote_error(member, initialized))), None)
    if isinstance(exc, (ConfigurationError, RemoteReadInterrupted)):
        return exc
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        hints = {
            401: "Set or renew KC_READER_MCP_TOKEN for this catalog endpoint and reload the reader.",
            403: "Check that the token's operator, audience and scope have access to this catalog.",
            404: "Check the MCP endpoint path in KC_READER_MCP_URL.",
            429: "Wait before retrying the catalog read.",
            503: "The catalog is temporarily unavailable. Retry when it is ready.",
        }
        hint = hints.get(code, "Check the configured catalog endpoint and service status.")
        delay = exc.response.headers.get("retry-after", "")
        if code in (429, 503) and re.fullmatch(r"[0-9]{1,6}", delay):
            hint += f" The service requests a wait of {int(delay)} seconds."
        return ConfigurationError(f"The configured catalog returned HTTP {code}. {hint}")
    if isinstance(exc, httpx.TransportError):
        return RemoteReadInterrupted("The connection to the remote catalog was interrupted. Check connectivity and retry.")
    if isinstance(exc, McpError) and exc.error.message == "Session terminated":
        if initialized:
            return RemoteReadInterrupted("The remote catalog session ended (HTTP 404). Reconnect to its MCP endpoint.")
        return ConfigurationError("The catalog endpoint returned HTTP 404. Check the MCP path in KC_READER_MCP_URL.")
    if isinstance(exc, RuntimeError) and str(exc).startswith("Unsupported protocol version from the server"):
        return ConfigurationError("The remote MCP protocol version is incompatible. Check the catalog server version.")
    return None


async def _check_remote_content(response):
    if response.request.method == "POST" and response.status_code == 200:
        kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind not in {"application/json", "text/event-stream"}:
            raise ConfigurationError("The endpoint did not return an MCP response. Check the MCP path in KC_READER_MCP_URL.")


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
    return [*installed, Path(__file__).resolve().parent.parent.parent / "semantic-curation"]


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
    for plugin in plugin_candidates():
        try:
            metadata = json.loads((plugin / "plugin.json").read_bytes())
        except (OSError, ValueError):
            continue
        if (not isinstance(metadata, dict) or metadata.get("name") != "semantic-curation"
                or version_tuple(metadata.get("version")) < (1, 37, 0)):
            continue
        skill = plugin / SKILL
        if not uv:
            raise ConfigurationError("Install uv on the reader host to connect to the local catalog.")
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
    raise LocalCatalogMissing(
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
        text = text.removeprefix(f"Error executing tool {name}: ")
        if text == f"Unknown tool: {name}":
            raise ConfigurationError(f"The configured catalog lacks {name}. Connect a compatible Semantic Curation runtime.")
        token = os.environ.get("KC_READER_MCP_TOKEN")
        raise UpstreamToolError(text.replace(token, "[redacted]") if token else text)
    data = result.structuredContent
    if not isinstance(data, dict):
        raise UpstreamToolError("The catalog returned an incompatible response. Connect Semantic Curation 1.37.0 or later.")
    return data


@asynccontextmanager
async def connect(mode=None):
    """Select one connection for the lifetime of this reader session."""
    if mode is None:
        desktop_google = os.environ.get("KC_READER_DESKTOP_GCLOUD") == "true"
        mode = "gcloud" if desktop_google else os.environ.get("KC_READER_BACKEND", "auto")
    if mode not in ("auto", "gcloud", "catalog"):
        raise ConfigurationError("Choose auto, gcloud or catalog for KC_READER_BACKEND.")
    remote = hosted_settings() if mode != "gcloud" else None
    local = None
    if mode != "gcloud" and remote is None:
        try:
            local = await asyncio.to_thread(local_parameters)
        except LocalCatalogMissing:
            if mode == "catalog" or os.environ.get("KC_READER_PLUGIN_ROOT"):
                raise
    if remote is None and local is None:
        from google_api import GoogleAPIClient
        from google_catalog import GoogleCatalog

        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10), follow_redirects=False) as http:
            yield GoogleCatalog(GoogleAPIClient(http))
        return
    initialized = False
    try:
        async with AsyncExitStack() as stack:
            if remote:
                url, headers = remote
                http = await stack.enter_async_context(httpx.AsyncClient(
                    headers=headers, timeout=httpx.Timeout(READ_TIMEOUT.total_seconds(), connect=15),
                    follow_redirects=False, event_hooks={"response": [_check_remote_content]},
                ))
                reader, writer, session_id = await stack.enter_async_context(streamable_http_client(url, http_client=http))
            else:
                reader, writer = await stack.enter_async_context(stdio_client(local))
            session = await stack.enter_async_context(ClientSession(reader, writer, read_timeout_seconds=READ_TIMEOUT))
            response = await session.initialize()
            initialized = True
            if response.serverInfo.name != "Knowledge Catalog Domains":
                raise ConfigurationError("The configured server is not the Knowledge Catalog Domains MCP.")

            async def call(name, args):
                if name == "list_domains" and "_reader_publication" in args:
                    raise ConfigurationError("A pinned Google publication requires the Reader's gcloud connection.")
                try:
                    if name == "list_catalog_projects":
                        from reader_projects import public_page

                        token = args.get("page_token", "")
                        if remote and token:
                            raise ValueError("The remote catalog lists its configured projects in a single page.")
                        page = await call_read(session, name, {"discover": remote is None, "page_token": token})
                        source = "configured" if remote or page.get("discovery_note") else "google"
                        return public_page({**page, "source": source}, token)
                    if name == "list_domains":
                        args = {k: v for k, v in args.items() if k not in ("_reader_location", "_reader_native")}
                    return await call_read(session, name, args)
                except McpError as exc:
                    if remote and (issue := _remote_error(exc, bool(session_id()))):
                        raise issue from None
                    raise

            yield call
    except Exception as exc:
        if remote and (issue := _remote_error(exc, initialized)):
            raise issue from None
        if not initialized:
            raise ConfigurationError("Could not initialize Knowledge Catalog Domains. Check the catalog configuration and host logs.") from None
        raise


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

    async def read(self, name, args):
        # An HTTP error can end the transport while its request still waits for an MCP response.
        request = asyncio.create_task(self.call(name, args))
        try:
            done, _ = await asyncio.wait((request, self.task), return_when=asyncio.FIRST_COMPLETED)
            if request in done and not request.cancelled() and request.exception() is None:
                return request.result()
            if self.error is not None:
                raise self.error
            if request not in done:
                raise ClosedResourceError
            return request.result()
        finally:
            if not request.done():
                request.cancel()
                await asyncio.gather(request, return_exceptions=True)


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
            try:
                if connection.error is not None:
                    raise connection.error
                if connection.call is None:
                    raise RuntimeError("The catalog connection closed during startup.")
                return await connection.read(name, args)
            except (BrokenResourceError, ClosedResourceError, EndOfStream, RemoteReadInterrupted, McpError) as exc:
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
