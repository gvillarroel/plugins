"""OpenAI composer domain mentions for the negotiated MCP 2025-11-25 protocol."""

from functools import wraps
from typing import Annotated

from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field

MENTION_TOOL = "mention_domains"
RESOURCE_TEMPLATE = "kc-domain://catalog/{domain_id}"


def register_mentions(mcp, store):
    # FastMCP 1.x builds initialize options internally in both stdio and HTTP.
    # Its low-level get_capabilities hook and extensible ServerCapabilities
    # model let us add the published extension without replacing either transport.
    server = mcp._mcp_server
    original = server.get_capabilities

    @wraps(original)
    def get_capabilities(*args, **kwargs):
        caps = original(*args, **kwargs)
        extensions = {
            **(getattr(caps, "extensions", None) or {}),
            "openai/mentions": {"searchTool": MENTION_TOOL},
        }
        return caps.model_copy(update={"extensions": extensions})

    server.get_capabilities = get_capabilities

    @mcp.tool(
        name=MENTION_TOOL,
        title="Mention a domain",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
        meta={"ui": {"visibility": ["app"]}},
    )
    def mention(query: Annotated[str, Field(max_length=256)]) -> CallToolResult:
        """Return domain headers matching the user's composer query. Empty text lists up to 30 domains."""
        links = [
            {
                "type": "resource_link",
                "uri": RESOURCE_TEMPLATE.format(domain_id=row["id"]),
                "name": row["id"],
                "title": f"{row['title']} · {row['id']}",
                "mimeType": "application/json",
            }
            for row in store.mention_headers(query)
        ]
        return CallToolResult(content=[], structuredContent={"items": links})

    @mcp.resource(RESOURCE_TEMPLATE, name="domain_header", mime_type="application/json")
    def read_header(domain_id: str) -> dict:
        """Resolve a mention to its registered domain ID and title."""
        return store.domain_header(domain_id)
