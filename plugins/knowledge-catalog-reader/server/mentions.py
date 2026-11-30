"""Resolve composer mentions to small domain headers using the reader's directory."""

from functools import wraps
from typing import Annotated

from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field


TOOL = "mention_catalog_domains"
URI = "kc-domain://catalog/{domain_id}"


def register_mentions(mcp, find):
    low_level = mcp._mcp_server
    original = low_level.get_capabilities

    @wraps(original)
    def capabilities(*args, **kwargs):
        caps = original(*args, **kwargs)
        extensions = dict(getattr(caps, "extensions", None) or {})
        extensions["openai/mentions"] = {"searchTool": TOOL}
        return caps.model_copy(update={"extensions": extensions})

    low_level.get_capabilities = capabilities

    @mcp.tool(name=TOOL, title="Mention a catalog domain",
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
              meta={"ui": {"visibility": ["app"]}})
    async def mention(query: Annotated[str, Field(max_length=256)]) -> CallToolResult:
        """Suggest domain references from this catalog for the chat composer."""
        page = await find(query=query, limit=30)
        links = []
        for domain in page["domains"]:
            title = f"{domain['title']} · {domain['id']}"
            if domain.get("project"):
                title += " · " + domain["project"]
            links.append({"type": "resource_link", "uri": URI.format(domain_id=domain["id"]),
                          "name": domain["id"], "title": title, "mimeType": "application/json"})
        return CallToolResult(content=[], structuredContent={"items": links})

    @mcp.resource(URI, name="catalog_domain_reference", mime_type="application/json")
    async def reference(domain_id: str) -> dict:
        """Resolve an exact domain ID to its header for use with get_domain_consumption."""
        page = await find(query=domain_id, limit=1)
        if not page["domains"] or page["domains"][0]["id"] != domain_id:
            raise ValueError("This catalog has no domain with that ID.")
        return page["domains"][0]
