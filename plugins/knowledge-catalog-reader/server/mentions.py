"""Resolve composer mentions to small domain headers using the reader's directory."""

from functools import wraps
from typing import Annotated

from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field
from reader import NATIVE_URI, SCOPED_URI
from snapshot_ref import TEMPLATE as SNAPSHOT_URI


TOOL = "mention_catalog_domains"
URI = "kc-domain://catalog/{domain_id}"


def register_mentions(mcp, find, security=None, other_extensions=None):
    low_level = mcp._mcp_server
    original = low_level.get_capabilities

    @wraps(original)
    def capabilities(*args, **kwargs):
        caps = original(*args, **kwargs)
        extensions = dict(getattr(caps, "extensions", None) or {})
        extensions.update(other_extensions or {})
        extensions["openai/mentions"] = {"searchTool": TOOL}
        return caps.model_copy(update={"extensions": extensions})

    low_level.get_capabilities = capabilities

    @mcp.tool(name=TOOL, title="Mention a catalog domain",
              annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True),
              meta={"ui": {"visibility": ["app"]}, **(security or {})})
    async def mention(query: Annotated[str, Field(max_length=256)]) -> CallToolResult:
        """Suggest domain references from this catalog for the chat composer."""
        page = await find(query=query, limit=30)
        links = []
        for domain in page["domains"]:
            title = f"{domain['title']} · {domain['id']}"
            if domain.get("project"):
                title += " · " + domain["project"]
            if domain.get("location"):
                title += " · " + domain["location"]
            if domain.get("state") == "native_domain":
                title += " · Google data domain"
            links.append({"type": "resource_link", "uri": domain["reference"],
                          "name": domain["id"], "title": title, "mimeType": "application/json"})
        return CallToolResult(content=[], structuredContent={"items": links})

    @mcp.resource(URI, name="catalog_domain_reference", mime_type="application/json")
    async def reference(domain_id: str) -> dict:
        """Resolve an exact domain ID to its header for use with get_domain_consumption."""
        page = await find(query=domain_id, limit=2)
        matches = [domain for domain in page["domains"] if domain["id"] == domain_id]
        if not matches:
            if page.get("complete") is False:
                raise ValueError("No visible domain with that ID was found. Some Google catalog scopes could not be checked.")
            raise ValueError("This catalog has no domain with that ID.")
        if len(matches) > 1:
            raise ValueError("This ID occurs in multiple catalog locations. Choose a project-qualified reference.")
        return matches[0]

    async def resolve_home(template, project, location, domain_id):
        uri = template.format(project=project, location=location, domain_id=domain_id)
        page = await find(query=uri, project=project, limit=1)
        if not page["domains"]:
            if page.get("complete") is False:
                raise ValueError("Google could not verify this domain within the selected project's visible resources.")
            raise ValueError("No visible domain matches this project, location and ID.")
        return page["domains"][0]

    @mcp.resource(SCOPED_URI, name="catalog_domain_home", mime_type="application/json")
    async def scoped_reference(project: str, location: str, domain_id: str) -> dict:
        """Resolve an editorial domain in one hosting project and location."""
        return await resolve_home(SCOPED_URI, project, location, domain_id)

    @mcp.resource(NATIVE_URI, name="google_data_domain", mime_type="application/json")
    async def native_reference(project: str, location: str, domain_id: str) -> dict:
        """Resolve a Google data domain with native asset bindings."""
        return await resolve_home(NATIVE_URI, project, location, domain_id)

    @mcp.resource(SNAPSHOT_URI, name="catalog_publication", mime_type="application/json")
    async def pinned_publication(project: str, location: str, domain_id: str, revision: str,
                                 stamp: str, group_uid: str, anchor: str) -> dict:
        """Verify and return the header of one physical Google publication."""
        uri = SNAPSHOT_URI.format(project=project, location=location, domain_id=domain_id, revision=revision,
                                  stamp=stamp, group_uid=group_uid, anchor=anchor)
        page = await find(query=uri, project=project, limit=1)
        return page["domains"][0]
