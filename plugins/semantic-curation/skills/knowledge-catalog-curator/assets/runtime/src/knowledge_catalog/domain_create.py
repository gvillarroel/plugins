"""Explicit creation of a Google DataDomain and scoped, restartable operation tracking."""

import re

from . import domain_home
from .domain_provider import _DomainClient, validate_binding
from .gcp import CatalogError
from .workflow import Workflow


def can_create(home, project, location):
    try:
        cfg = Workflow.read_config(home.resolve())
    except (ValueError, OSError, RecursionError):
        return False
    return (
        cfg["writes_enabled"]
        and project in cfg["allowed_projects"]
        and location in Workflow.domain_locations(cfg, project)
    )


def _field(value, label, max_length, required=True):
    if not isinstance(value, str) or "\0" in value or len(value) > max_length:
        raise ValueError(f"Check {label}. The limit is {max_length} characters.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"Enter {label}.")
    return value


def _parse_operation(client, binding, raw, expected_operation=None):
    operation = raw.get("name")
    if not isinstance(operation, str) or not re.fullmatch(
        r"projects/[^/]+/locations/[^/]+/operations/[A-Za-z0-9_-]{1,256}", operation
    ):
        raise CatalogError("Google returned an invalid operation name.")
    scoped = f"{client.parent}/operations/{operation.rsplit('/', 1)[1]}"
    if not client._resource_name_matches(operation, scoped) or (
        expected_operation is not None and operation != expected_operation
    ):
        raise CatalogError("The Google operation belongs to another resource.")
    metadata = raw.get("metadata", {})
    if not isinstance(metadata, dict) or (
        "target" in metadata and not client._resource_name_matches(metadata["target"], binding)
    ):
        raise CatalogError("Google returned metadata from a different operation.")
    done = raw.get("done", False)
    result_keys = raw.keys() & {"error", "response"}
    if type(done) is not bool or len(result_keys) != int(done):
        raise CatalogError("Google returned an inconsistent operation state.")
    result = {
        "project": client.project,
        "location": client.location,
        "binding": binding,
        "operation": operation,
        "done": done,
        "status": "pending",
    }
    if "error" in raw:
        error = raw["error"]
        if not isinstance(error, dict) or type(error.get("code")) is not int:
            raise CatalogError("Google returned an unreadable operation error.")
        return {**result, "status": "failed", "error_code": error["code"]}
    if "response" in raw:
        resource = raw["response"]
        if not isinstance(resource, dict) or not client._resource_name_matches(resource.get("name"), binding):
            raise CatalogError("The operation did not confirm the requested domain.")
        uid = resource.get("uid")
        if not isinstance(uid, str) or not uid.strip() or len(uid) > 256:
            raise CatalogError("Google did not confirm the identity of the new domain.")
        return {**result, "status": "created", "uid": uid}
    return result


def start(store, project, location, id, title, contact_name, contact_role, description=""):
    client = _DomainClient(project, location)
    if not isinstance(id, str):
        raise ValueError("Enter the domain ID.")
    binding = validate_binding(f"{client.parent}/dataDomains/{id}")
    body = {
        "displayName": _field(title, "the domain name", 200),
        "description": _field(description, "the description", 4096, required=False),
        "contacts": {
            "identities": [
                {
                    "contactName": _field(contact_name, "the owner’s name", 200),
                    "contactRole": "owner",
                }
            ]
        },
    }
    if contact_role != "owner":
        raise ValueError("Google requires a contact with the owner role to create a domain.")
    if not can_create(store.path.parent, project, location):
        raise ValueError(
            "To create a Google domain, enable writes with kc configure, allow the project, "
            "and select its location in the server configuration."
        )
    with store._transaction(write=True) as conn:
        # Older standalone native creations can predate a local editorial domain.
        routes = conn.execute(
            "SELECT DISTINCT project,location FROM google_domain_creations WHERE binding LIKE ?",
            (f"%/dataDomains/{id}",),
        ).fetchall()
        if routes and (project, location) not in {tuple(row) for row in routes}:
            raise ValueError("A Google creation for this domain ID is registered in another project or location.")
        domain_home.claim(conn, id, project, location)
    try:
        raw = client._request("POST", f"{client.parent}/dataDomains", params={"dataDomainId": id}, body=body)
    except CatalogError as error:
        if str(error).startswith("Knowledge Catalog HTTP 409:"):
            raise CatalogError(
                "Google already reserved that ID (HTTP 409). Check the directory and recent operations."
            ) from None
        raise
    result = _parse_operation(client, binding, raw)
    with store._transaction(write=True) as conn:
        conn.execute(
            "INSERT INTO google_domain_creations(project,location,binding,operation) VALUES (?,?,?,?) "
            "ON CONFLICT(operation) DO NOTHING",
            (project, location, binding, result["operation"]),
        )
        saved = conn.execute(
            "SELECT project,location,binding FROM google_domain_creations WHERE operation=?",
            (result["operation"],),
        ).fetchone()
        if tuple(saved) != (project, location, binding):
            raise CatalogError("Google returned an operation already associated with a different domain.")
    return result


def status(store, project, location, operation):
    client = _DomainClient(project, location)
    if not isinstance(operation, str) or not 1 <= len(operation) <= 512:
        raise ValueError("Enter the name of a creation operation started by this plugin.")
    with store._transaction() as conn:
        saved = conn.execute(
            "SELECT binding FROM google_domain_creations WHERE project=? AND location=? AND operation=?",
            (project, location, operation),
        ).fetchone()
    if not saved:
        raise ValueError("The plugin has no record of that operation in this project and location.")
    # Google can return a canonical numeric project number. Make the authenticated GET
    # with the original project after checking exact operation ownership in this store.
    path = f"{client.parent}/operations/{operation.rsplit('/', 1)[1]}"
    return _parse_operation(client, saved[0], client._request("GET", path), expected_operation=operation)
