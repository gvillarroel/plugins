"""The Google project and region that own an editorial domain across its revisions."""

import json
import re

from .domain_provider import _LOCATION, _PROJECT, validate_binding


def project_id(value):
    if not isinstance(value, str) or not re.fullmatch(_PROJECT, value):
        raise ValueError("Select a valid GCP project ID or project number.")
    return value


def coordinates(project, location):
    project_id(project)
    if not isinstance(location, str) or not re.fullmatch(_LOCATION, location):
        raise ValueError("Select a valid Google Cloud location.")
    return project, location


def binding_home(binding):
    parts = validate_binding(binding).split("/")
    return parts[1], parts[3]


def receipt_home(receipt):
    if receipt.get("scope_mode") == "entry_group":
        return coordinates(receipt.get("project"), receipt.get("location"))
    return binding_home(receipt.get("binding"))


def registered_homes(conn, domain_id):
    from .domain_google_proof import storage_evidence

    row = conn.execute("SELECT binding,revision FROM domains WHERE id=?", (domain_id,)).fetchone()
    if not row:
        return set()
    if row[0]:
        return {binding_home(row[0])}
    homes = set()
    rows = conn.execute(
        "SELECT binding,step,value FROM google_import_receipts WHERE domain_id=? AND step LIKE 'complete/%'",
        (domain_id,),
    )
    for name, step, raw in rows:
        try:
            item = json.loads(raw)
            if not (isinstance(item, dict) and item.get("scope_mode") == "entry_group"
                    and item.get("domain_id") == domain_id and item.get("entry_group") == name
                    and step == "complete/" + item["confirmation"]
                    and item.get("editorial_content_version") == "v1"):
                continue
            project, location = receipt_home(item)
            storage_evidence(item, {"id": domain_id, "revision": row[1], "project": project, "location": location})
        except (ValueError, TypeError, KeyError):
            # An unreadable receipt provides no evidence for automatic migration.
            continue
        homes.add((project, location))
    return homes


def migrate(conn):
    """Recover existing bindings and verified receipts without changing editorial revisions."""
    ids = conn.execute("SELECT id FROM domains WHERE id NOT IN (SELECT domain_id FROM domain_homes)")
    for (domain_id,) in ids.fetchall():
        homes = registered_homes(conn, domain_id)
        if len(homes) == 1:
            conn.execute("INSERT OR IGNORE INTO domain_homes VALUES (?,?,?)", (domain_id, *homes.pop()))


def resolve(domain, project=None, location=None):
    home = domain["project"], domain["location"]
    if home[0] is not None:
        if (project is not None and project != home[0]) or (location is not None and location != home[1]):
            raise ValueError(f"This domain belongs to Google project {home[0]} in {home[1]}.")
        return home
    if project is None or location is None:
        raise ValueError("Select both the GCP project and location for this domain.")
    return coordinates(project, location)


def check_reservation(conn, domain_id, project, location):
    saved = conn.execute("SELECT project,location FROM domain_homes WHERE domain_id=?", (domain_id,)).fetchone()
    if saved and tuple(saved) != (project, location):
        raise ValueError(f"This domain belongs to Google project {saved[0]} in {saved[1]}.")
    return saved is not None


def claim(conn, domain_id, project, location):
    """Reserve a destination in the same write transaction as its first use."""
    destination = coordinates(project, location)
    if check_reservation(conn, domain_id, *destination):
        return
    known = registered_homes(conn, domain_id)
    if known and destination not in known:
        raise ValueError("Select a project and location already registered for this domain.")
    conn.execute("INSERT INTO domain_homes VALUES (?,?,?)", (domain_id, *destination))
