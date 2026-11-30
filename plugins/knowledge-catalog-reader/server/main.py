"""Serve domain references and consumption locations to native MCP hosts."""

from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from mentions import register_mentions
from citations import read_citation
from reader import consumption, find_domains
from upstream import connect, shared_connection
from view import CARD_META, register_card


def create_server():
    @asynccontextmanager
    async def lifespan(_):
        async with shared_connection(connect) as read_upstream:
            yield read_upstream

    server = FastMCP(
        "Knowledge Catalog Reader",
        instructions="Find domain references and their consumption locations. Specify a project to disambiguate titles.",
        lifespan=lifespan,
    )
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

    @server.tool(title="Find catalog domains", annotations=read, structured_output=True, meta=CARD_META)
    async def find_catalog_domains(query: str = "", project: str | None = None, limit: int = 30,
                                   offset: int = 0, location: str | None = None) -> dict[str, Any]:
        """Find domain references by ID or title, optionally within a hosting project and location."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await find_domains(read_upstream, query=query, project=project, limit=limit, offset=offset, location=location)

    @server.tool(title="Get domain consumption sources", annotations=read, structured_output=True, meta=CARD_META)
    async def get_domain_consumption(reference: str, project: str | None = None, revision: int | None = None,
                                     status: str = "approved", kind: str | None = None,
                                     limit: int = 25, offset: int = 0, origin: str = "auto") -> dict[str, Any]:
        """Locate consumption resources and evidence. Choose auto, google or workspace for the read origin."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await consumption(read_upstream, reference=reference, project=project, revision=revision,
                                 status=status, kind=kind, limit=limit, offset=offset, origin=origin)

    @server.tool(title="Read a catalog citation", annotations=read, structured_output=True)
    async def read_catalog_citation(reference: str, content_key: str, citation_index: int, revision: int,
                                    status: str, origin: str, project: str | None = None) -> dict[str, Any]:
        """Read one zero-based citation of an approved or pending record at an exact google or workspace revision."""
        read_upstream = server.get_context().request_context.lifespan_context
        return await read_citation(read_upstream, reference, content_key, citation_index, revision, status, origin, project)

    register_mentions(server, find_catalog_domains)
    register_card(server)
    return server


if __name__ == "__main__":
    create_server().run("stdio")
