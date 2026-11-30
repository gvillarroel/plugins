"""Serve domain references and consumption locations to native MCP hosts."""

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from mentions import register_mentions
from reader import consumption, find_domains
from upstream import connect


def create_server():
    server = FastMCP(
        "Knowledge Catalog Reader",
        instructions="Find domain references and their consumption locations. Specify a project to disambiguate titles.",
    )
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

    @server.tool(title="Find catalog domains", annotations=read, structured_output=True)
    async def find_catalog_domains(query: str = "", project: str | None = None, limit: int = 30,
                                   offset: int = 0) -> dict[str, Any]:
        """Find scoped domain references by ID or title, optionally within one hosting project."""
        async with connect() as call:
            return await find_domains(call, query=query, project=project, limit=limit, offset=offset)

    @server.tool(title="Get domain consumption sources", annotations=read, structured_output=True)
    async def get_domain_consumption(reference: str, project: str | None = None, revision: int | None = None,
                                     status: str = "approved", kind: str | None = None,
                                     limit: int = 25, offset: int = 0, origin: str = "auto") -> dict[str, Any]:
        """Locate consumption resources and evidence. Choose auto, google or workspace for the read origin."""
        async with connect() as call:
            return await consumption(call, reference=reference, project=project, revision=revision,
                                     status=status, kind=kind, limit=limit, offset=offset, origin=origin)

    register_mentions(server, find_catalog_domains)
    return server


if __name__ == "__main__":
    create_server().run("stdio")
