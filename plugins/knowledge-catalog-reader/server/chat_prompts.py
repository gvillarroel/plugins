"""Conversation prompts for the active Reader document and ordinary MCP clients."""

import json
from typing import Literal

from reader import validate_catalog_scope


def register_chat_prompts(server):
    @server.prompt(name="catalog-open", title="Open Knowledge Catalog Reader")
    def catalog_open() -> str:
        """Open the Reader in this conversation."""
        return ("If inspect_reader_view is available, use it to identify the already open Reader. "
                "Otherwise call open_catalog_reader with {} and display its interactive result.")

    @server.prompt(name="catalog-project", title="Change the Reader project in chat")
    def catalog_project(project: str | None = None, location: str | None = None) -> str:
        """Show project choices or switch this conversation to a project's directory."""
        validate_catalog_scope(project, location)
        scope = {key: value for key, value in (("project", project), ("location", location)) if value is not None}
        target = {"view": "directory" if project else "projects", **scope}
        fallback = ("Call find_catalog_domains with the same project and location using the Google connection "
                    "and show its result." if project else "Use list_reader_projects if the host can only show text.")
        return (f"Use navigate_reader_view with {json.dumps(target)} on the active Reader panel. "
                f"If this host does not offer panel tools, call open_catalog_reader with {json.dumps(scope)}. {fallback}")

    @server.prompt(name="catalog-view", title="Show a domain view in this conversation")
    def catalog_view(view: Literal["domain", "glossary", "context", "taxonomy", "sources", "ontology", "counts", "assets"],
                     reference: str | None = None, status: Literal["approved", "pending"] | None = None) -> str:
        """Open a section of the displayed domain or a named publication."""
        if reference is not None and (len(reference) > 512 or not reference.strip() or any(ord(c) < 32 for c in reference)):
            raise ValueError("Use a domain ID, title or exact catalog reference.")
        if view in {"counts", "assets"} and status is not None:
            raise ValueError("Counts and assets apply to the whole publication. Choose a content view for an approval filter.")
        kind = {"domain": "all", "sources": "source", "glossary": "glossary", "context": "context", "taxonomy": "taxonomy"}
        target = {"view": "records" if view in kind else {"ontology": "graph"}.get(view, view)}
        if view in kind:
            target["kind"] = kind[view]
        if reference is not None:
            target["reference"] = reference
        if status is not None:
            target["status"] = status
        tool = {"counts": "get_catalog_counts", "assets": "list_catalog_assets"}.get(view, "get_domain_consumption")
        graph = (" Request analysis records first and follow the selected record's read_graph call. "
                 "If several analyses match, present the choices." if view == "ontology" else "")
        return ("Use inspect_reader_view for the current domain and its publication. "
                "If a qualified reference names a different project or region, navigate to that directory first. "
                f"Call navigate_reader_view with {json.dumps(target)} on that panel. "
                f"If panel tools are unavailable, use {tool} to display the requested view in this conversation. "
                "Use the same connection, exact domain reference, revision and publication from this conversation. "
                "Resolve an ambiguous project or domain with find_catalog_domains before displaying it." + graph)
