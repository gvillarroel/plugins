"""Serve domain references and consumption locations to native MCP hosts."""

from contextlib import AsyncExitStack, asynccontextmanager
import os
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from mentions import register_mentions
from citations import read_citation
from assets import catalog_assets
from chatgpt_settings import SETTINGS_CAPABILITY, register_settings, stored_scope
from chat_prompts import register_chat_prompts
from counts import catalog_counts
from compact import json_tool
from documents import read_record_document
from graphs import read_catalog_graph as project_analysis
from records import read_catalog_value
from reader import consumption, find_domains, validate_catalog_scope
from reader_projects import configured_page, validate_token
from upstream import ConfigurationError, RemoteReadInterrupted, UpstreamToolError, connect, shared_connection
from view import CARD_META, register_card


Connection = Literal["configured", "google"]


def create_server(*, connector=None, **settings):
    @asynccontextmanager
    async def lifespan(_):
        async with AsyncExitStack() as stack:
            configured = await stack.enter_async_context(shared_connection(connector or connect))
            # A hosted server's injected transport owns its identity. Only a local
            # Reader can select its machine's gcloud connection independently.
            google = configured if connector else await stack.enter_async_context(
                shared_connection(lambda: connect("gcloud")))
            yield {"configured": configured, "google": google}

    server = FastMCP(
        "Knowledge Catalog Reader",
        instructions="For requests to change an already-open panel, prefer its navigate_reader_view and inspect_reader_view tools when the host exposes them. Use open_catalog_reader to open a new Reader card. Keep the selected project, location, domain reference, revision, approval state and connection when reading.",
        lifespan=lifespan, **settings,
    )
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
    auth = settings.get("auth")
    security = {"securitySchemes": [{"type": "oauth2", "scopes": auth.required_scopes}]} if auth else {}

    local_preferences = auth is None and connector is None and not settings.get("stateless_http")
    entrypoints = {"openai/ui": {"entrypoints": [{"type": "global"}, {"type": "thread"}]}}

    @json_tool(server, title="List available Google Cloud projects", annotations=read, meta=security)
    async def list_reader_projects(page_token: str = "", connection: Connection = "google") -> dict[str, Any]:
        """List project IDs and display names. Pass next_page_token to continue with the same connection."""
        validate_token(page_token)
        if not local_preferences:
            if page_token:
                raise ValueError("Hosted project choices are returned in a single page.")
            return configured_page("This connector offers the projects configured by its administrator.", hosted=True)
        call = server.get_context().request_context.lifespan_context[connection]
        try:
            return await call("list_catalog_projects", {"page_token": page_token})
        except (ConfigurationError, RemoteReadInterrupted, UpstreamToolError):
            if page_token:
                raise ValueError("Could not load more projects from the configured connection.") from None
            return {"projects": [], "next_page_token": "", "source": "unavailable",
                    "discovery_note": "Could not list projects from the configured catalog. Check the connection or enter a project ID."}

    @json_tool(server, title="Open Knowledge Catalog Reader", annotations=read, meta={**CARD_META, **entrypoints, **security})
    async def open_catalog_reader(project: str | None = None, location: str | None = None) -> dict[str, Any]:
        """Open a new Reader card, optionally scoped to a GCP project and region. Use navigate_reader_view for a mounted panel."""
        if local_preferences and project is None and location is None:
            defaults = stored_scope()
            project, location = defaults.get("project"), defaults.get("location")
        validate_catalog_scope(project, location)
        configured = (os.environ.get("KC_READER_MCP_URL") or os.environ.get("KC_READER_PLUGIN_ROOT")
                      or os.environ.get("KC_READER_BACKEND") == "catalog")
        preferred = "configured" if configured and project is None and location is None else "google"
        return {"state": "reader_home", "preferred_connection": preferred,
                "scope": {k: v for k, v in (("project", project), ("location", location)) if v is not None},
                "message": "Choose Browse domains to read the directory. "
                "In text clients, call find_catalog_domains with an optional project and location."}

    register_chat_prompts(server)

    @json_tool(server, title="Find catalog domains", annotations=read, meta={**CARD_META, **security})
    async def find_catalog_domains(query: str = "", project: str | None = None, limit: int = 30,
                                   offset: int = 0, location: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Find domain references by ID or title, optionally within a hosting project and location."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await find_domains(read_upstream, query=query, project=project, limit=limit, offset=offset, location=location)

    @json_tool(server, title="Get domain consumption sources", annotations=read, meta={**CARD_META, **security})
    async def get_domain_consumption(reference: str, project: str | None = None, revision: int | None = None,
                                     status: str = "approved", kind: str | None = None,
                                     limit: int = 25, offset: int = 0, origin: str = "auto",
                                     expected_publication: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Locate consumption resources and evidence. Choose auto, google or workspace for the read origin."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await consumption(read_upstream, reference=reference, project=project, revision=revision,
                                 status=status, kind=kind, limit=limit, offset=offset, origin=origin,
                                 expected_publication=expected_publication)

    @json_tool(server, title="Read a catalog citation", annotations=read, meta=security)
    async def read_catalog_citation(reference: str, content_key: str, citation_index: int, revision: int,
                                    status: str, origin: str, project: str | None = None,
                                    expected_publication: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Read one zero-based citation of an approved or pending record at an exact google or workspace revision."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await read_citation(read_upstream, reference, content_key, citation_index, revision, status, origin, project,
                                   expected_publication)

    @json_tool(server, title="Read a published catalog record", annotations=read, meta=security)
    async def read_catalog_record(reference: str, content_key: str, revision: int, status: str,
                                  origin: str = "google", project: str | None = None,
                                  value_path: str | None = None, expected_publication: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Read a published record or select a field with an RFC 6901 JSON Pointer. The digest covers the full record."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await read_catalog_value(read_upstream, reference, content_key, revision, status, origin, project, value_path,
                                        expected_publication)

    @json_tool(server, title="Read a captured source document", annotations=read, meta=security)
    async def read_catalog_document(reference: str, content_key: str, citation_index: int, revision: int,
                                    status: str, origin: str, project: str | None = None, offset: int = 0,
                                    limit: int = 4000, expected_publication: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Read a character page of the captured document cited by an exact record version."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await read_record_document(read_upstream, reference, content_key, citation_index, revision,
                                          status, origin, project, offset, limit, expected_publication)

    @json_tool(server, title="List a domain's Google assets", annotations=read, meta={**CARD_META, **security})
    async def list_catalog_assets(reference: str, project: str | None = None, revision: int | None = None,
                                  limit: int = 25, offset: int = 0, expected_publication: str | None = None,
                                  expected_inventory: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """List verified BigQuery tables for one domain revision, with metadata URLs and approval semantics."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await catalog_assets(read_upstream, reference, project, revision, limit, offset, expected_publication,
                                    expected_inventory)

    @json_tool(server, title="Read the domain ontology graph", annotations=read, meta={**CARD_META, **security})
    async def read_catalog_graph(reference: str, content_key: str, revision: int, status: str,
                                 origin: str = "google", project: str | None = None,
                                 expected_publication: str | None = None, connection: Connection = "configured",
                                 projection: Literal["full", "pane"] = "full", offset: int = 0) -> dict[str, Any]:
        """Read the witnessed RDF schema. The pane projection pages graph labels, definitions and directed edges."""
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await project_analysis(read_upstream, reference, content_key, revision, status, origin, project,
                                      expected_publication, projection, offset)

    @json_tool(server, title="Count a domain's editorial records", annotations=read, meta={**CARD_META, **security})
    async def get_catalog_counts(reference: str, project: str | None = None, revision: int | None = None,
                                 expected_publication: str | None = None, connection: Connection = "configured") -> dict[str, Any]:
        """Count approved, pending and projected editorial records. Definitions use each version's is_definition flag.

        taxonomy counts classifications, category counts topic groups, and concept/relation count individual topic
        records. Read an analysis for its connected ontology graph or open taxonomy records for their broader links.
        """
        read_upstream = server.get_context().request_context.lifespan_context[connection]
        return await catalog_counts(read_upstream, reference, project, revision, expected_publication)

    if local_preferences:
        register_settings(server, list_reader_projects)
    register_mentions(server, find_catalog_domains, security, {"openai/settings": SETTINGS_CAPABILITY} if local_preferences else {})
    register_card(server)
    return server


if __name__ == "__main__":
    create_server().run("stdio")
