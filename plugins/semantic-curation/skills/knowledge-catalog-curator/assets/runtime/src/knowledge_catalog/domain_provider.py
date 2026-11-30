"""Domain-scoped Google Knowledge Catalog reads and bounded skill handoffs.

A binding is the full Google DataDomain resource, never a display name, label,
entry group or project. A successful scoped search is evidence of inclusion
even when an entry lives in a different project from its owning domain.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import google.auth
from google.auth.credentials import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

from .gcp import CatalogClient, CatalogError

DOCS = "https://docs.cloud.google.com/knowledge-catalog/docs/"
DAK = "https://github.com/GoogleCloudPlatform/data-agent-kit-plugin/blob/1.3.0/skills/"
TOOLBOX = "https://github.com/googleapis/mcp-toolbox/blob/v1.9.0/internal/prebuiltconfigs/tools/dataplex.yaml"
PLUGIN = "https://github.com/GoogleCloudPlatform/knowledge-catalog-plugin/tree/0.5.4"
_PROJECT = r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})"
_LOCATION = r"[a-z][a-z0-9-]{0,62}"
_ID = r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?"
_PARENT = rf"projects/({_PROJECT})/locations/({_LOCATION})"
_DOMAIN = re.compile(rf"{_PARENT}/dataDomains/({_ID})")
_ENTRY = re.compile(rf"{_PARENT}/entryGroups/(@?[A-Za-z0-9_-]+)/entries/([^\x00-\x1f\x7f]+)")
# A star in Knowledge Catalog search is literal. Use the documented time filter
# for the default discovery of indexed resources across systems and locations.
_ALL_ENTRIES = "updatetime>=1970-01-01"


def _gcloud_path() -> str | None:
    configured = os.environ.get("KC_GCLOUD_PATH")
    if configured:
        if not Path(configured).is_absolute() or not shutil.which(configured):
            raise CatalogError("KC_GCLOUD_PATH must be the absolute path to the gcloud executable.")
        return configured
    found = shutil.which("gcloud")
    if not found and os.name == "nt":
        for root in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
            directory = os.environ.get(root)
            if directory:
                candidate = Path(directory, "Google", "Cloud SDK", "google-cloud-sdk", "bin", "gcloud.cmd")
                if candidate.is_file():
                    return str(candidate)
    return found


def google_auth_mode() -> str:
    """Pick one principal source for a call; never change it in response to a permission failure."""
    mode = os.environ.get("KC_GOOGLE_AUTH", "auto").strip().lower()
    if mode in ("adc", "gcloud"):
        return mode
    if mode != "auto":
        raise CatalogError("Set KC_GOOGLE_AUTH to auto, gcloud or adc.")
    return "gcloud" if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and _gcloud_path() else "adc"


def _gcloud(*args, failure: str) -> str:
    executable = _gcloud_path()
    if not executable:
        raise CatalogError("Install the Google Cloud CLI or set KC_GCLOUD_PATH to the executable.")
    try:
        result = subprocess.run(
            [executable, *args, "--quiet", "--verbosity=error"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise CatalogError("gcloud timed out. Check the connection and the active session.") from None
    except OSError:
        raise CatalogError("The MCP server could not start gcloud. Check KC_GCLOUD_PATH.") from None
    if result.returncode:
        raise CatalogError(failure)
    return result.stdout.strip()


def gcloud_project() -> str:
    """Read the active SDK configuration, including CLOUDSDK_CORE_PROJECT overrides."""
    failure = "Select a project with gcloud config set project PROJECT_ID or provide its ID."
    project = _gcloud("config", "get", "project", failure=failure)
    if not re.fullmatch(_PROJECT, project):
        raise CatalogError(failure)
    return project


class _GcloudCredentials(Credentials):
    """A session-local CLI bearer. AuthorizedSession refreshes it once if the service returns 401."""

    def __init__(self, quota_project):
        super().__init__()
        self._quota_project_id = quota_project

    def refresh(self, request):
        failure = (
            "gcloud could not obtain a credential. Check the active account and run gcloud auth login."
        )
        token = _gcloud("auth", "print-access-token", failure=failure)
        if len(token) > 65_536 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
            raise CatalogError(failure)
        self.token = token


class _CatalogSession(AuthorizedSession):
    def request(self, *args, **kwargs):
        try:
            return super().request(*args, **kwargs)
        except GoogleAuthError:
            raise CatalogError("Google could not refresh the server credential. Check Application Default Credentials (ADC).") from None


def google_session(project: str) -> AuthorizedSession:
    """Shared server-side auth for the fixed Google REST and managed MCP endpoints."""
    if not isinstance(project, str) or not re.fullmatch(_PROJECT, project):
        raise ValueError("Enter a valid Google Cloud project ID or number.")
    return _authorized_session(project)


def _authorized_session(project: str | None) -> AuthorizedSession:
    """Project discovery can authenticate before a project has been selected."""
    quota_project = os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT") or None
    if quota_project and not re.fullmatch(_PROJECT, quota_project):
        raise CatalogError("GOOGLE_CLOUD_QUOTA_PROJECT must be a valid project ID or project number.")
    if google_auth_mode() == "gcloud":
        credentials = _GcloudCredentials(quota_project or project)
    else:
        try:
            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"], quota_project_id=quota_project
            )
        except GoogleAuthError:
            raise CatalogError(
                "Configure Application Default Credentials (ADC) for this server."
            ) from None
    return _CatalogSession(credentials, max_refresh_attempts=1)


class _DomainClient(CatalogClient):
    @property
    def session(self):
        if self._session is None:
            self._session = google_session(self.project)
        return self._session


def validate_binding(binding: str) -> str:
    if not isinstance(binding, str) or not _DOMAIN.fullmatch(binding):
        raise ValueError("Use projects/PROJECT/locations/REGION/dataDomains/DOMAIN.")
    return binding


def _client(binding, session):
    project, location, _ = _DOMAIN.fullmatch(validate_binding(binding)).groups()
    return _DomainClient(project, location, session=session)


def _domain_row(binding, data):
    row = {
        "binding": binding,
        "uid": data.get("uid", ""),
        "title": data.get("displayName") or binding.rsplit("/", 1)[-1],
        "description": data.get("description", ""),
        "parent": data.get("parentDataDomain", ""),
        "updated_at": data.get("updateTime", ""),
    }
    if not all(isinstance(value, str) for value in row.values()):
        raise CatalogError("Google returned unreadable domain fields.")
    if row["parent"] and not _DOMAIN.fullmatch(row["parent"]):
        raise CatalogError("Google returned an invalid parent domain reference.")
    return row


def _pages(fetch, collection):
    token = ""
    seen = set()
    while True:
        page = fetch(token)
        rows = page.get(collection, [])
        if not isinstance(rows, list) or page.get("unreachable", []) != []:
            raise CatalogError("Google returned incomplete results. Retry the query.")
        yield from rows
        token = page.get("nextPageToken", "")
        if not isinstance(token, str) or token in seen:
            raise CatalogError("Google returned inconsistent pagination.")
        if not token:
            return
        seen.add(token)


def list_google_domains(project: str, location: str, *, session=None) -> list[dict]:
    """A project/region directory of domain headers; no content of the domains."""
    client = _DomainClient(project, location, session=session)
    collection = f"{client.parent}/dataDomains"

    def fetch(token):
        params = {"pageSize": 100, "pageToken": token}
        return client._request("GET", collection, params=params)

    domains = {}
    for data in _pages(fetch, "dataDomains"):
        name = data.get("name") if isinstance(data, dict) else None
        match = _DOMAIN.fullmatch(name) if isinstance(name, str) else None
        if not match or not client._resource_name_matches(name, f"{collection}/{match[3]}"):
            raise CatalogError(
                "The Google directory returned a domain outside the requested project or location."
            )
        row = _domain_row(name, data)
        if domains.setdefault(name, row) != row:
            raise CatalogError("The domain changed during pagination. Retry the query.")
    return list(domains.values())


def domain_context(binding: str, *, session=None) -> dict:
    """Read the selected domain's own configuration, plus its explicit parent edge."""
    client = _client(binding, session)
    data = client._request("GET", binding)
    # The service can canonicalize a project ID to its numeric project number.
    if not client._resource_name_matches(data.get("name"), binding):
        raise CatalogError("Google returned a different domain than the one requested.")
    return {**_domain_row(binding, data), "canonical_binding": data["name"]}


def _entry_parts(reference):
    match = _ENTRY.fullmatch(reference) if isinstance(reference, str) and len(reference) <= 4096 else None
    if not match or any(part in {"", ".", ".."} for part in match[4].split("/")):
        raise ValueError("The reference does not identify a Knowledge Catalog entry.")
    return match


def _source(binding, result):
    entry = result.get("dataplexEntry") if isinstance(result, dict) else None
    if not isinstance(entry, dict):
        raise CatalogError("Google search returned an unreadable entry.")
    name = entry.get("name")
    try:
        _entry_parts(name)
    except ValueError as error:
        raise CatalogError("Google search returned an invalid entry reference.") from error
    source = entry.get("entrySource", {})
    if not isinstance(source, dict):
        raise CatalogError("Google search returned unreadable metadata.")
    row = {
        "id": "gcp-" + hashlib.sha256(f"{binding}\n{name}".encode()).hexdigest()[:32],
        "kind": "source",
        "subtype": source.get("system") or "knowledge-catalog",
        "title": source.get("displayName") or entry.get("fullyQualifiedName") or name.rsplit("/", 1)[-1],
        "reference": name,
        "description": source.get("description", ""),
    }
    if any(not isinstance(value, str) for value in row.values()):
        raise CatalogError("Google search returned unreadable entry fields.")
    return row


def discover(binding: str, query: str | None = None, *, session=None) -> list[dict]:
    """Collect a complete page sequence. No retry ever widens the domain scope."""
    client = _client(binding, session)
    if query is not None and (not isinstance(query, str) or not query.strip() or len(query) > 20_000):
        raise ValueError("Enter a query of 1 to 20,000 characters.")

    def fetch(token):
        params = {
            "query": query or _ALL_ENTRIES,
            "contexts": binding,
            "semanticSearch": True,
            "pageSize": 100,
            "pageToken": token,
        }
        return client._request(
            "POST", f"projects/{client.project}/locations/global:searchEntries", params=params
        )

    sources = {}
    for result in _pages(fetch, "results"):
        row = _source(binding, result)
        if sources.setdefault(row["reference"], row) != row:
            raise CatalogError("The metadata changed during pagination. Retry the search.")
    return list(sources.values())


def _members(binding, references, session):
    if (
        not isinstance(references, list)
        or len(references) > 50
        or not all(isinstance(r, str) for r in references)
    ):
        raise ValueError("Select up to 50 references from this domain.")
    for reference in references:
        _entry_parts(reference)
    if not references:
        return []
    # Search is domain-aware. A direct getEntry or lookupContext call on its own
    # would only prove the credential's access, not membership of this domain.
    visible = {row["reference"]: row for row in discover(binding, session=session)}
    if not all(reference in visible for reference in references):
        raise ValueError("The current domain search does not include a selected entry.")
    return [visible[reference] for reference in dict.fromkeys(references)]


def _own_context(raw, reference):
    """Project identifiable self metadata only. A LookupContext response can
    include fully expanded adjacent tables, terms, joins and other domains.
    Never forward that graph opaquely to a domain-scoped application.
    """
    if not isinstance(raw, str) or len(raw) > 2_000_000:
        raise CatalogError("The context returned by Google is unreadable or too large.")
    try:
        root = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise CatalogError("Google returned invalid context JSON.") from error
    records = root
    if isinstance(root, dict):
        records = root.get("resources", root.get("requestedResources", [root]))
    if not isinstance(records, list):
        raise CatalogError("The context from Google contains no identifiable entries.")
    for item in records:
        if not isinstance(item, dict) or (item.get("catalogEntry") or item.get("resource")) != reference:
            continue
        own = {
            key: item[key] for key in ("description", "displayName", "type") if isinstance(item.get(key), str)
        }
        business = item.get("business_descriptions", {})
        if isinstance(business, dict) and isinstance(business.get("overview"), str):
            own["overview"] = business["overview"]
        technical = item.get("technical_metadata", {})
        schema = technical.get("schema") if isinstance(technical, dict) else None
        schema = item.get("schema", schema)
        if isinstance(schema, dict):
            schema = schema.get("fields", schema.get("columns"))
        if isinstance(schema, list):
            own["schema"] = [
                {
                    key: field[key]
                    for key in ("name", "type", "description", "mode")
                    if isinstance(field.get(key), str)
                }
                for field in schema
                if isinstance(field, dict) and isinstance(field.get("name"), str)
            ]
        return own
    raise CatalogError("The Google context does not identify the requested entry.")


def asset_context(binding: str, reference: str, *, session=None) -> dict:
    client = _client(binding, session)
    (source,) = _members(binding, [reference], client.session)
    location = _entry_parts(reference)[2]
    result = client._request(
        "POST",
        f"projects/{client.project}/locations/{location}:lookupContext",
        body={"resources": [reference], "options": {"format": "json", "context_budget": "10000"}},
    )
    own = _own_context(result.get("context", "{}"), reference)
    return {"binding": binding, "reference": reference, "title": source["title"], "context": own}


def capabilities() -> list[dict]:
    """The Google service's launch stage is independent of how this app uses it.

    Toolbox 1.9.0 and Data Agent Kit 1.3.0 are pinned to reviewed inventories.
    The local package does not depend on an external coding agent being installed.
    """
    result = []

    def add(key, title, stage, mode, host, doc, description, tools=()):
        result.append(
            {
                "id": key,
                "title": title,
                "stage": stage,
                "mode": mode,
                "host": host,
                "url": doc if doc.startswith("https://") else DOCS + doc,
                "description": description,
                "tools": list(tools),
                "can_prepare": mode == "handoff",
            }
        )

    search = ("search_entries", "lookup_entry", "search_aspect_types", "lookup_context")
    add(
        "data-domains",
        "Google domain and hierarchy",
        "Preview",
        "live",
        "Codex / Cloud",
        "data-domains-use",
        "Read the registered domain’s properties and its parent domain reference.",
        ("dataDomains.list", "dataDomains.get"),
    )
    add(
        "domain-discovery",
        "Search by domain",
        "Preview",
        "live",
        "Codex / Cloud",
        "reference/rest/v1/projects.locations/searchEntries",
        "Discover indexed entries within the selected Google domain.",
        ("searchEntries",),
    )
    add(
        "lookup-context",
        "Source context",
        "Preview",
        "live",
        "Codex / Cloud",
        "retrieve-data-context",
        "Verify domain membership and retrieve the entry description and schema.",
        ("lookupContext",),
    )
    add(
        "google-mcp-entry",
        "Google entry metadata",
        "GA",
        "live",
        "Codex / Cloud",
        "reference/rest/v1/projects.locations.entryGroups.entries/get",
        "Read a synchronized entry through the Google REST API after checking its domain membership.",
        ("entries.get",),
    )
    add(
        "knowledge-catalog-discovery",
        "Discovery with MCP Toolbox",
        "Beta",
        "handoff",
        "Codex",
        PLUGIN,
        "Prepare a query for metadata, aspects and quality checks on verified entries.",
        (*search, "search_dq_scans"),
    )
    add(
        "knowledge-catalog-enrich",
        "Enrichment with MCP Toolbox",
        "Beta",
        "handoff",
        "Codex",
        TOOLBOX,
        "Prepare profiling, discovery, quality and insights tasks with the Toolbox enrich toolset.",
        (
            "search_entries",
            "lookup_entry",
            "lookup_context",
            "generate_data_insights",
            "get_data_insights",
            "generate_data_profile",
            "get_data_profile",
            "discover_metadata",
            "get_discovery_results",
            "check_data_quality",
            "get_data_quality_results",
            "get_operation",
            "get_run_status",
        ),
    )
    product_tools = (
        "list_data_products",
        "get_data_product",
        "list_data_assets",
        "get_data_asset",
        "create_data_product",
        "update_data_product",
        "create_data_asset",
        "update_data_asset",
        "update_data_product_aspects",
        "get_operation",
    )
    add(
        "data-products",
        "Data products and assets",
        "GA",
        "handoff",
        "Codex",
        "data-products-overview",
        "Prepare work on the identified data product’s assets and access groups.",
        (*search, *product_tools),
    )
    add(
        "remote-mcp",
        "Knowledge Catalog remote MCP",
        "GA",
        "handoff",
        "Cloud",
        "use-remote-mcp",
        "Use the optional managed server for search and lookup. Its lookup_context operation is in Preview.",
        ("search_entries", "lookup_entry", "lookup_context"),
    )
    add(
        "data-products-mcp",
        "Data products remote MCP",
        "Preview",
        "handoff",
        "Cloud",
        "reference/mcp",
        "Prepare to use the managed /mcp/data-products endpoint.",
        (*product_tools, "list_data_product_aspect_types", "search_entries", "lookup_context"),
    )
    add(
        "discover-assets",
        "Discover assets with Data Agent Kit",
        "GA",
        "handoff",
        "Codex",
        DAK + "discover-assets/SKILL.md",
        "Prepare verified sources for Google’s discover-assets skill in the coding agent.",
        ("search_entries", "lookup_context"),
    )
    add(
        "curate-context",
        "Curate context with Data Agent Kit",
        "Preview",
        "handoff",
        "Codex",
        DAK + "curate-context/SKILL.md",
        "Prepare an OKF v0.2 context set for editing, validation and publication with kcmd.",
        ("kcmd init", "kcmd pull", "kcmd push --dry-run", "kcmd push"),
    )
    add(
        "knowledge-studio",
        "Knowledge Studio and context sets",
        "Preview",
        "handoff",
        "Cloud",
        "knowledge-studio",
        "Explore the graph of a context set in Knowledge Studio.",
    )
    add(
        "enrichment-tasks",
        "Enrichment tasks",
        "Preview",
        "handoff",
        "Cloud",
        "about-enrichment-tasks",
        "Prepare sources and review the proposals generated for a context set.",
    )
    add(
        "governance-workflows",
        "Change requests and batch approvals",
        "Preview",
        "handoff",
        "Cloud",
        "about-governance-workflows",
        "Prepare changes to entries and relationships for review in Google Cloud.",
    )
    add(
        "entitlements",
        "Request data product access",
        "GA",
        "handoff",
        "Cloud",
        "data-products-overview",
        "Identify the product, its access group and the recipient of access.",
    )
    add(
        "glossaries",
        "Glossaries, categories and terms",
        "GA",
        "handoff",
        "Cloud",
        "manage-glossaries",
        "Identify the target glossary, its terms and the selected entries before linking them.",
    )
    add(
        "aspects",
        "Aspects and entry types",
        "GA",
        "handoff",
        "Cloud",
        "metadata-overview",
        "Prepare metadata definitions and aspect assignments for the selected entries.",
    )
    add(
        "structured-scans",
        "Data quality, profiling and discovery",
        "GA",
        "handoff",
        "Cloud",
        "auto-data-quality-overview",
        "Prepare a quality scan, table profile or Cloud Storage discovery scan.",
    )
    add(
        "unstructured-profile",
        "Unstructured content profiling",
        "Preview",
        "handoff",
        "Cloud",
        "release-notes#June_11_2026",
        "Prepare a REST profiling request for a BigQuery object table.",
    )
    add(
        "bigquery-graph",
        "BigQuery Graph metadata",
        "Preview",
        "handoff",
        "Cloud",
        "release-notes#September_14_2026",
        "Search indexed BigQuery graphs within the selected domain.",
    )
    add(
        "connectors",
        "Database connectors",
        "Preview",
        "handoff",
        "Cloud",
        "connectors",
        "Select an Oracle, MySQL, SQL Server or PostgreSQL connector and its entry group.",
    )
    add(
        "dbt",
        "Import dbt metadata",
        "GA",
        "handoff",
        "Cloud",
        "dbt-transfer",
        "Prepare dbt artifacts, semantics and relationships for import.",
    )
    add(
        "lineage",
        "Data lineage",
        "GA",
        "handoff",
        "Cloud",
        "about-data-lineage",
        "Check the origin and downstream impact of assets and verify each node’s domain membership.",
    )
    add(
        "lineage-mcp",
        "Data lineage MCP",
        "Preview",
        "handoff",
        "Cloud",
        "use-lineage-mcp",
        "Prepare to trace dependencies with the data lineage MCP service.",
    )
    add(
        "curator",
        "Local metadata curator",
        "Local",
        "runtime",
        "Codex",
        "metadata-overview",
        "The kc CLI analyzes documents and tables, compares concepts, validates RDF and exports revisions.",
        ("analyze", "review", "history", "diff", "export", "plan"),
    )
    # Managed services and external toolboxes are possible operators. Publish the corresponding
    # Google API reads explicitly so a client can use its own authenticated REST session.
    for row in result:
        key = row["id"]
        if key in {"remote-mcp", "knowledge-catalog-discovery", "discover-assets", "curate-context"}:
            row["read_api"] = {"service": "dataplex.googleapis.com",
                               "methods": ["projects.locations.searchEntries",
                                           "projects.locations.entryGroups.entries.get", "projects.locations.lookupContext"]}
        elif key in {"data-products", "data-products-mcp"}:
            row["read_api"] = {"service": "dataplex.googleapis.com",
                               "methods": ["projects.locations.dataProducts.get",
                                           "projects.locations.dataProducts.dataAssets.get"]}
        elif key in {"lineage", "lineage-mcp"}:
            row["read_api"] = {"service": "datalineage.googleapis.com",
                               "methods": ["projects.locations.searchLinks"]}
    return result


def skill_handoff(
    binding: str, capability_id: str, *, references: list[str] | None = None, session=None
) -> dict:
    """Prepare operator input for an official skill/toolset; no external mutation or task is dispatched."""
    validate_binding(binding)
    capability = next(
        (row for row in capabilities() if row["id"] == capability_id and row["can_prepare"]), None
    )
    if capability is None:
        raise ValueError("This capability does not support a handoff to an external tool.")
    selected = _members(binding, references if references is not None else [], session)
    instructions = [
        f"Work within Google domain {binding}.",
        capability["description"],
        "Start with the selected references. To expand the selection, "
        "verify each entry’s membership using searchEntries with contexts set to this domain.",
        "Read a synchronized source's current metadata through the domain-scoped Google REST lookup. "
        "For related assets, repeat the membership check for each exact reference before reading or showing it.",
    ]
    if capability_id in {"curate-context", "knowledge-studio", "enrichment-tasks"}:
        instructions.append(
            "Specify the target context set by project, location and entryGroup. "
            "Check that it is assigned to this task before editing the set."
        )
    if capability_id == "curate-context":
        instructions.append(
            "Use the kc-curate-context edition in a workspace dedicated to this domain. "
            "Check the target in catalog.yaml and preview the changes with kcmd push --dry-run "
            "before authorizing publication of this revision."
        )
    if capability_id in {"discover-assets", "curate-context"}:
        instructions.append(
            "Create this domain’s local skills workspace with kc domains skills. "
            f"Follow the local kc-{capability_id} edition through the dedicated Codex or Claude Code entry point. "
            "The workspace includes the pinned Google Data Agent Kit 1.3.0 sources for provenance."
        )
    if capability_id == "knowledge-catalog-enrich" or capability_id in {
        "structured-scans",
        "unstructured-profile",
    }:
        instructions.append(
            "Choose the scan type and verified entry. Check the cost and configuration, "
            "run the scan in Google if authorized and review the completed job."
        )
    return {
        "status": "prepared",
        "binding": binding,
        "capability_id": capability_id,
        **{key: capability[key] for key in ("title", "stage", "host", "url", "tools")},
        **({"read_api": capability["read_api"]} if "read_api" in capability else {}),
        "references": [row["reference"] for row in selected],
        "instructions": " ".join(instructions),
    }
