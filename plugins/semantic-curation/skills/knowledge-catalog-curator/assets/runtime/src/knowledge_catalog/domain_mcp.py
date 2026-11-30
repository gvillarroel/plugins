"""Read a verified domain member through the Google REST API or its managed MCP."""

from __future__ import annotations

import json
import os

import requests

from . import domain_provider as google
from .gcp import API_ROOT, CatalogError
from .workflow import Workflow

ENDPOINT = "https://dataplex.googleapis.com/mcp"
PROTOCOL = "2026-07-28"
DISCOVERY = "https://dataplex.googleapis.com/$discovery/rest"


def endpoint(transport):
    if transport not in ("rest", "managed_mcp"):
        raise ValueError("Choose rest or managed_mcp as the Google transport.")
    return API_ROOT.rstrip("/") if transport == "rest" else ENDPOINT


def _rpc(session, method, params):
    headers = {"Accept": "application/json", "MCP-Protocol-Version": PROTOCOL, "Mcp-Method": method}
    if method == "tools/call":
        headers["Mcp-Name"] = params["name"]
    meta = {
        "io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientInfo": {"name": "knowledge-catalog-domains", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": meta}}
    try:
        response = session.post(ENDPOINT, headers=headers, json=body, timeout=20, allow_redirects=False)
    except requests.RequestException as error:
        raise CatalogError("Could not connect to Google MCP. Check the network connection.") from error
    if response.status_code == 401:
        raise CatalogError("Google MCP rejected the credentials. Renew the Google session and retry.")
    if response.status_code == 403:
        raise CatalogError(
            "Google MCP denied access. Check IAM, the Dataplex API and the quota project."
        )
    if response.status_code != 200:
        raise CatalogError(f"Google MCP returned HTTP {response.status_code}.")
    try:
        message = response.json()
    except ValueError as error:
        raise CatalogError("Google MCP returned an unreadable JSON response.") from error
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or message.get("id") != body["id"]:
        raise CatalogError("The Google MCP response belongs to a different call.")
    result = message.get("result")
    if "error" in message or not isinstance(result, dict) or result.get("isError"):
        # Upstream diagnostics can include hidden entry data. Report only typed errors to the conversation.
        raise CatalogError(
            "Google MCP rejected the operation. Check access to the entry and its availability."
        )
    if result.get("resultType", "complete") != "complete":
        raise CatalogError("Google MCP returned an incomplete result.")
    return result


def _lookup_available(session):
    cursor = ""
    seen = set()
    while True:
        result = _rpc(session, "tools/list", {"cursor": cursor} if cursor else {})
        tools = result.get("tools")
        if not isinstance(tools, list):
            raise CatalogError("The Google MCP tool directory is unreadable.")
        if any(isinstance(tool, dict) and tool.get("name") == "lookup_entry" for tool in tools):
            return True
        cursor = result.get("nextCursor", "")
        if not cursor:
            return False
        if not isinstance(cursor, str) or cursor in seen:
            raise CatalogError("The Google MCP directory returned inconsistent pagination.")
        seen.add(cursor)


def _rest_available(session):
    path = "resources/projects/resources/locations/resources/entryGroups/resources/entries/methods/get/id"
    try:
        response = session.get(DISCOVERY, params={"version": "v1"}, timeout=20, allow_redirects=False)
        if response.status_code != 200:
            raise CatalogError(f"Google REST discovery returned HTTP {response.status_code}.")
        data = response.json()
    except (requests.RequestException, ValueError) as error:
        raise CatalogError("Google REST discovery did not return a readable API description.") from error
    for key in path.split("/"):
        data = data.get(key) if isinstance(data, dict) else None
    return data == "dataplex.projects.locations.entryGroups.entries.get"


def status(home, transport="rest"):
    """Public tool discovery and local defaults. IAM is checked by authenticated catalog reads."""
    target = endpoint(transport)
    notes = []
    config = {}
    if (home / "config.json").is_file():
        try:
            config = Workflow.read_config(home)
        except (OSError, ValueError):
            notes.append("Check the local configuration created with kc configure.")
    project = (
        os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("CLOUDSDK_CORE_PROJECT") or config.get("project", "")
    )
    location = (
        os.getenv("KC_GOOGLE_LOCATION") or os.getenv("CLOUDSDK_COMPUTE_REGION") or config.get("location", "")
    )
    auth = ""
    try:
        auth = google.google_auth_mode()
        if auth == "gcloud" and not project:
            project = google.gcloud_project()
    except CatalogError as error:
        notes.append(str(error))
    direct = transport == "rest"
    lookup = "entries.get" if direct else "lookup_entry"
    service = "Google Knowledge Catalog REST API" if direct else "Google MCP"
    supported = []
    try:
        with requests.Session() as public:
            if (_rest_available(public) if direct else _lookup_available(public)):
                supported.append(lookup)
        reachable = True
        if not supported:
            notes.append(f"{service} does not advertise {lookup}.")
    except CatalogError as error:
        reachable = False
        notes.append(str(error))
    return {
        "endpoint": target,
        "transport": transport,
        "reachable": reachable,
        "tools": supported,
        "auth_mode": auth,
        "project": project,
        "location": location,
        "message": " ".join(notes) or f"{service} responded. Reading a catalog entry verifies catalog access.",
    }


def _entry_payload(result):
    payload = result.get("structuredContent")
    if payload is None:
        blocks = result.get("content")
        if isinstance(blocks, list) and len(blocks) == 1 and isinstance(blocks[0], dict):
            if blocks[0].get("type") == "text" and isinstance(blocks[0].get("text"), str):
                try:
                    payload = json.loads(blocks[0]["text"])
                except ValueError:
                    pass
    entry = payload.get("entry") if isinstance(payload, dict) else None
    if not isinstance(entry, dict):
        raise CatalogError("Google MCP returned no structured metadata for the entry.")
    return entry


def lookup_member(binding, reference, transport="rest"):
    endpoint(transport)
    project = google.validate_binding(binding).split("/")[1]
    with google.google_session(project) as session:
        # A domain can contain an entry in another project. Only a contexts-scoped
        # search on the home project establishes membership before the entry GET.
        google._members(binding, [reference], session)
        entry_project, location, _, _ = google._entry_parts(reference).groups()
        if transport == "rest":
            client = google._DomainClient(entry_project, location, session=session)
            entry = client._request(
                "GET", reference,
                params={
                    "view": "BASIC",
                    "fields": "name,entryType,fullyQualifiedName,createTime,updateTime,entrySource(displayName,description,system)",
                },
            )
        else:
            args = {"projectId": project, "location": location, "entry": reference, "view": "BASIC"}
            entry = _entry_payload(_rpc(session, "tools/call", {"name": "lookup_entry", "arguments": args}))
    if entry.get("name") != reference:
        raise CatalogError("Google returned a different entry than the one you selected.")
    details = {
        key: entry[key]
        for key in ("name", "entryType", "fullyQualifiedName", "createTime", "updateTime")
        if isinstance(entry.get(key), str)
    }
    source = entry.get("entrySource", {})
    if isinstance(source, dict):
        details.update(
            (key, source[key])
            for key in ("displayName", "description", "system")
            if isinstance(source.get(key), str)
        )
    return details
