"""Serve domain references and consumption locations to native MCP hosts."""

from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from mentions import register_mentions
from citations import read_citation
from assets import catalog_assets
from counts import catalog_counts
from compact import json_tool
from documents import read_record_document
from graphs import read_catalog_graph as project_analysis
from records import read_catalog_value
from reader import consumption, find_domains
from upstream import connect, shared_connection
from view import CARD_META, register_card


def create_server(*, connector=None, **settings):
    @asynccontextmanager
    async def lifespan(_):
        async with shared_connection(connector or connect) as read_upstream:
            yield read_upstream

    server = FastMCP(
        "Knowledge Catalog Reader",
        instructions="Find a domain and keep its returned reference, revision and approval state when reading records or captured documents.",
        lifespan=lifespan, **settings,
    )
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
    auth = settings.get("auth")
    security = {"securitySchemes": [{"type": "oauth2", "scopes": auth.required_scopes}]} if auth else {}

    @json_tool(server, title="Find catalog domains", annotations=read, meta={**CARD_META, **security})
    async def find_catalog_domains(query: str = "", project: str | None = None, limit: int = 30,
                                   offset: int = 0, location: str | None = None) -> dict[str, Any]:
        """Find domain references by ID or title, optionally within a hosting project and location."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await find_domains(read_upstream, query=query, project=project, limit=limit, offset=offset, location=location)

    @json_tool(server, title="Get domain consumption sources", annotations=read, meta={**CARD_META, **security})
    async def get_domain_consumption(reference: str, project: str | None = None, revision: int | None = None,
                                     status: str = "approved", kind: str | None = None,
                                     limit: int = 25, offset: int = 0, origin: str = "auto",
                                     expected_publication: str | None = None) -> dict[str, Any]:
        """Locate consumption resources and evidence. Choose auto, google or workspace for the read origin."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await consumption(read_upstream, reference=reference, project=project, revision=revision,
                                 status=status, kind=kind, limit=limit, offset=offset, origin=origin,
                                 expected_publication=expected_publication)

    @json_tool(server, title="Read a catalog citation", annotations=read, meta=security)
    async def read_catalog_citation(reference: str, content_key: str, citation_index: int, revision: int,
                                    status: str, origin: str, project: str | None = None,
                                    expected_publication: str | None = None) -> dict[str, Any]:
        """Read one zero-based citation of an approved or pending record at an exact google or workspace revision."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await read_citation(read_upstream, reference, content_key, citation_index, revision, status, origin, project,
                                   expected_publication)

    @json_tool(server, title="Read a published catalog record", annotations=read, meta=security)
    async def read_catalog_record(reference: str, content_key: str, revision: int, status: str,
                                  origin: str = "google", project: str | None = None,
                                  value_path: str | None = None, expected_publication: str | None = None) -> dict[str, Any]:
        """Read a published record or select a field with an RFC 6901 JSON Pointer. The digest covers the full record."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await read_catalog_value(read_upstream, reference, content_key, revision, status, origin, project, value_path,
                                        expected_publication)

    @json_tool(server, title="Read a captured source document", annotations=read, meta=security)
    async def read_catalog_document(reference: str, content_key: str, citation_index: int, revision: int,
                                    status: str, origin: str, project: str | None = None, offset: int = 0,
                                    limit: int = 4000, expected_publication: str | None = None) -> dict[str, Any]:
        """Read a character page of the captured document cited by an exact record version."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await read_record_document(read_upstream, reference, content_key, citation_index, revision,
                                          status, origin, project, offset, limit, expected_publication)

    @json_tool(server, title="List a domain's Google assets", annotations=read, meta={**CARD_META, **security})
    async def list_catalog_assets(reference: str, project: str | None = None, revision: int | None = None,
                                  limit: int = 25, offset: int = 0, expected_publication: str | None = None,
                                  expected_inventory: str | None = None) -> dict[str, Any]:
        """List verified BigQuery tables for one domain revision, with metadata URLs and approval semantics."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await catalog_assets(read_upstream, reference, project, revision, limit, offset, expected_publication,
                                    expected_inventory)

    @json_tool(server, title="Read the domain ontology graph", annotations=read, meta={**CARD_META, **security})
    async def read_catalog_graph(reference: str, content_key: str, revision: int, status: str,
                                 origin: str = "google", project: str | None = None,
                                 expected_publication: str | None = None) -> dict[str, Any]:
        """Follow an analysis record's read_graph to view its connected, witnessed RDF schema and review state."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await project_analysis(read_upstream, reference, content_key, revision, status, origin, project,
                                      expected_publication)

    @json_tool(server, title="Count a domain's editorial records", annotations=read, meta={**CARD_META, **security})
    async def get_catalog_counts(reference: str, project: str | None = None, revision: int | None = None,
                                 expected_publication: str | None = None) -> dict[str, Any]:
        """Count approved, pending and projected editorial records. Definitions use each version's is_definition flag.

        taxonomy counts classifications, category counts topic groups, and concept/relation count individual topic
        records. Read an analysis for its connected ontology graph or open taxonomy records for their broader links.
        """
        read_upstream = server.get_context().request_context.lifespan_context
        return await catalog_counts(read_upstream, reference, project, revision, expected_publication)

    register_mentions(server, find_catalog_domains, security)
    register_card(server)
    return server


if __name__ == "__main__":
    create_server().run("stdio")
