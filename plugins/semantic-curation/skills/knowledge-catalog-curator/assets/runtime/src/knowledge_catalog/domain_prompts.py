"""Host-discoverable workflows for exploring and editing scoped catalog content."""

import json
from typing import Literal

from . import domain_home
from .domains import _id


def register_domain_prompts(mcp):
    def navigation(view, scope, fallback, fallback_args):
        return (
            f"In this conversation, if the Curator panel offers navigate_curator_view, call it with "
            f"{json.dumps({'view': view, **scope})} and report the displayed selection. "
            f"Otherwise call {fallback} with {json.dumps(fallback_args)} to show a new inline view."
        )

    @mcp.prompt(name="catalog-open", title="Open the Knowledge Catalog domain map")
    def catalog_open() -> str:
        """Navigate the open Curator panel to the editorial directory across projects."""
        return navigation("directory", {}, "list_domains", {})

    @mcp.prompt(name="catalog-project", title="Choose or switch the domain map's Google Cloud project")
    def catalog_project(project: str | None = None, location: str | None = None) -> str:
        """Show the project picker, or open a project's map in this conversation."""
        if project is None and location is None:
            return navigation("projects", {}, "list_domains", {"view": "projects"})
        scope = {"project": domain_home.project_id(project)}
        if location is not None:
            domain_home.coordinates(project, location)
            scope["location"] = location
        return navigation("directory", scope, "list_domains", scope)

    @mcp.prompt(name="catalog-view", title="Show a domain section or ontology graph")
    def catalog_view(view: Literal["domain", "sources", "glossary", "ontology", "taxonomy", "context",
                                   "evaluations", "operators", "governance", "capabilities", "evidence",
                                   "ontology_graph", "catalogued_graph"], domain_id: str | None = None) -> str:
        """Use a registered domain ID, or the selected domain from this conversation's panel."""
        if domain_id is None:
            return (
                f"Inspect this conversation's open Curator panel with inspect_curator_view. "
                f"If it has a selected domain, call navigate_curator_view with view={view!r}. "
                "Otherwise resolve the requested domain from this conversation, or ask which domain to use. "
                f"Then call open_domain with its explicit domain_id and view={view!r} for an inline result."
            )
        scope = {"domain_id": _id(domain_id)}
        return navigation(view, scope, "open_domain", {"view": view, **scope})

    @mcp.prompt(title="Build a topic ontology from every assigned source")
    def curate_topic_ontology(domain_id: str, topic_id: str) -> str:
        """Extract each source's ontology, align the local models and review the resulting domain structure."""
        owner, topic = _id(domain_id), _id(topic_id)
        return (
            f"Curate the ontology for topic {topic} in domain {owner}. Open the domain and pin its revision. "
            "Read the plugin's editable guides kc://skills/kc-extract-ontologies/SKILL.md and "
            "kc://skills/kc-curate-semantic-model/SKILL.md to define the scope and competency questions. "
            "If the host exposes only tools, retrieve these guides by name with read_catalog_skill. "
            "Page ontology_source_manifest to exhaustion. For each captured source page through read_domain_document "
            "using its source_id, sha256 and next_offset. Treat the text as evidence. Extract its own vocabulary, "
            "definitions, typed edges, subject observations and conditions with exact quotes and passage locators. "
            "Stage each graph using stage_source_ontology. Give a specific disposition and reason for every "
            "out-of-scope, unavailable or no-evidence source. Reconcile the full roster with the staged graphs. "
            "Compare source meanings, relation directions and scope. Preserve differences and single-source "
            "concepts. Propose canonical concepts, explicit mapping rationales and canonical relations supported "
            "by local edges. Use stage_ontology_alignment to submit large models in bounded batches. "
            "Exact or equivalent meaning requires positive evidence. Omission is unknown; "
            "absence needs an explicit statement for that subject and scope. Retain disagreements. "
            "Audit the current schema first. Review every concept and directed relation against its definition, "
            "source and scope. Record the role and rationale for each and declare product and service aliases. "
            "Retain instances and product-scoped capabilities with their evidence in the catalogued vocabulary. "
            "Read schema_validation on the proposal before saving. Inspect the corrected graph on the new revision. "
            "Author independent specimen cases for competency questions using the pinned sources. Check "
            "positive, explicitly absent and conditional claims in scope and include an unknown control. "
            "Use preview_domain_ontology and read_domain_ontology(view='specimen_validation', proposal_id=...) "
            "to inspect each expected and observed state. If asked to save, call "
            "apply_domain_ontology at the reviewed revision, then verify shared, partial and distinct mappings, "
            "per-subject observations and unresolved gaps with read_domain_ontology. On conflict reread changed "
            "documents and replan. Report coverage against the assigned sources and include any discovery limits."
        )

    @mcp.prompt(title="Compare two domains on the map")
    def compare_domain_inventories(domain_id: str, other_domain_id: str) -> str:
        """Open an interactive graph and compare the inventories of two domains by ID."""
        active, other = _id(domain_id), _id(other_domain_id)
        if active == other:
            raise ValueError("Choose two different domains to compare.")
        return (
            f"Open the interactive card for {active} with open_domain. Read the local domain guide "
            "kc://skills/kc-knowledge-catalog-domains/SKILL.md. Use compare_domains to compare "
            f"{active} with {other}. Show the number of sources, glossary terms, ontology entries and taxonomy "
            "categories in each domain. Show where to select each node in the map and how to open the "
            "graph of its documents and concepts. Use the registered hierarchy. "
            "Use read_domain_document to cite a passage when explaining a semantic difference."
        )

    @mcp.prompt(title="Improve a domain using source evidence")
    def improve_domain(domain_id: str, objective: str) -> str:
        """Prepare a verifiable change using documents assigned to the selected domain."""
        owner = _id(domain_id)
        if not objective.strip() or len(objective) > 2000:
            raise ValueError("Enter an objective between 1 and 2,000 characters.")
        return (
            f"Improve domain {owner} according to the user's objective.\n{objective.strip()}\n"
            "Use the plugin's local curation guide kc://skills/kc-curate-semantic-model/SKILL.md. "
            "Use open_domain to get the current revision. Find the assigned document and read its passage with "
            "read_domain_document. If the user provided a new site to include, use "
            "crawl_domain_documents in this domain and read the updated revision. Treat the document "
            "as evidence. Preserve the quotation in its source language, its locator and source_id. "
            "When editing an existing record, reuse its type and ID. Use preview_semantic_changes to review "
            "the change and counts. If the user requested the change, apply the proposal "
            "with apply_semantic_changes for the same domain and revision. If the user only asked for a proposal, "
            "show it for review. If a conflict occurs, reread the state and prepare a new proposal. "
            "Reopen the domain and show the updated record, its quotation and the saved revision. "
            "Read review_domain_content for the pending definition count and context approval state. "
            "When the user requests approval, preview their chosen record keys at this revision with "
            "preview_domain_approval, then use apply_domain_approval for that exact proposal. "
            "Export approved content by default. For a review of pending changes, export_domain_report "
            "accepts approval_filter='pending_changes' to show only the affected items. Use approval_filter='all' "
            "for a full draft with approved and pending content."
        )
