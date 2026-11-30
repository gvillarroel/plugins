"""Create and verify the empty BigQuery table that commits a completed editorial publication."""

import base64
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from .gcp import CatalogError

VERSION = "v1"
PROTOCOL = "kc-publication-v1"
TABLE = "publication_receipt_v1"
LABEL = "kc_completion"
SCHEMA = {"fields": [{"name": "publication", "type": "STRING", "mode": "NULLABLE"}]}


def planned(store, domain_id, target, dataset, resource):
    """Preserve an existing legacy publication or resumable upload at its original address."""
    with store._transaction() as conn:
        rows = conn.execute("SELECT step,value FROM google_import_receipts WHERE domain_id=? AND binding=?",
                            (domain_id, target))
        legacy = False
        for step, value in rows:
            if step == "completion-v1/" + dataset:
                return True
            if step == "dataset/" + dataset or (step == "entry-group-uid" and "/entryGroups/" in target):
                legacy = True
            if step.startswith("complete/"):
                item = json.loads(value)
                if item.get("resource") == resource and item.get("domain_id") == domain_id:
                    return item.get("completion_protocol") == VERSION
        return not legacy


def marker_step(project, dataset):
    base = f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/datasets/{dataset}/tables"
    return {"protocol": PROTOCOL, "method": "POST", "url": base, "verify": {"method": "GET", "url": base + "/" + TABLE}}


def reserved(conn, domain_id, target, dataset):
    row = conn.execute("SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?",
                       (domain_id, target, "completion-v1/" + dataset)).fetchone()
    return row[0] if row else None


def reserve(conn, domain_id, target, dataset, confirmation):
    conn.execute("INSERT OR IGNORE INTO google_import_receipts VALUES(?,?,?,?)",
                 (domain_id, target, "completion-v1/" + dataset, confirmation))
    if reserved(conn, domain_id, target, dataset) != confirmation:
        raise ValueError("This revision already has a different publication confirmation. Use its original options or a new revision.")


def check_available(client):
    if not client.plan.get("completionMarker"):
        return
    table = client.get(client.plan["completionMarker"]["verify"]["url"], missing=True)
    if table is None:
        return
    try:
        saved = json.loads(table["description"])
        if saved["protocol"] == PROTOCOL and saved["confirmation"] == client.plan["confirmation"]:
            return
    except (KeyError, TypeError, ValueError):
        pass
    raise CatalogError("Another publication already occupies the Google completion marker.")


def _body(receipt):
    did, revision, mode = receipt["domain_id"], receipt["revision"], receipt["scope_mode"]
    project, location = receipt["project"], receipt["location"]
    resource = receipt["resource"]
    dataset = resource.rsplit("/", 1)[1]
    stamp = receipt["snapshot"] if mode == "entry_group" else receipt["assignment"].rsplit("dataset-", 1)[1]
    identity = ("entry_group", "entry_group_uid") if mode == "entry_group" else ("binding", "uid", "assignment", "assignment_uid")
    manifest = {"protocol": PROTOCOL, "domain_id": did, "revision": revision, "scope_mode": mode,
                "project": project, "location": location, "resource": resource, "dataset": dataset, "snapshot": stamp,
                "ledger": resource + "/tables/editorial_content_v1", "dataset_created": receipt["dataset_created"],
                "confirmation": receipt["confirmation"], "counts": receipt["counts"], "row_sha256": receipt["row_sha256"],
                **{key: receipt[key] for key in identity}}
    if receipt.get("native_entries"):
        manifest["native_entries"] = {key: receipt["native_entries"][key] for key in ("entry_group", "entry_group_uid")}
    description = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(description.encode()).digest()
    body = {"tableReference": {"projectId": project, "datasetId": dataset, "tableId": TABLE}, "schema": SCHEMA,
            "description": description, "labels": {LABEL: VERSION, "kc_domain": did, "kc_snapshot": stamp,
                    "kc_manifest": base64.b32encode(digest).decode().rstrip("=").lower()}}
    return body, {"protocol": PROTOCOL, "table": resource + "/tables/" + TABLE, "sha256": digest.hex()}


def marker_pin(receipt):
    return _body(receipt)[1]


def _check(remote, body, location):
    if (not isinstance(remote, dict) or remote.get("type") != "TABLE" or str(remote.get("numRows")) != "0"
            or str(remote.get("location", location)).lower() != location.lower()
            or any(remote.get(key) != body[key] for key in ("tableReference", "schema", "description"))
            or any(remote.get("labels", {}).get(key) != value for key, value in body["labels"].items())):
        raise CatalogError("The publication completion marker does not match the verified Google snapshot.")


def verify(get, receipt):
    body, pin = _body(receipt)
    if receipt.get("completion") != pin:
        raise CatalogError("The receipt lacks the exact Google publication completion marker.")
    table = body["tableReference"]
    url = marker_step(table["projectId"], table["datasetId"])["verify"]["url"]
    _check(get(url), body, receipt["location"])


def checked_owner(current, source, result):
    if ((current["project"], current["location"]) != (result["project"], result["location"])
            or current["revision"] < source["revision"]
            or current["id"] != source["id"] or (source["id"], source["revision"]) != (result["domain_id"], result["revision"])):
        raise CatalogError("The domain home or its revision history changed during publication.")
    original = source["binding"], source["google_uid"]
    live = current["binding"], current["google_uid"]
    if live != original and live != (result.get("binding"), result.get("uid")):
        raise CatalogError("The Google identity changed during publication.")
    if (result["scope_mode"] == "data_domain" and not current["binding"] and
            (current["parent_id"], current["parent_binding"]) != (source["parent_id"], source["parent_binding"])):
        raise CatalogError("The parent domain changed while its Google binding was being created.")
    return current


def owner(store, conn, source, result):
    return checked_owner(store._summary(conn, source["id"]), source, result)


def record(store, source, result, hierarchy=None):
    from .domains import _log

    target = result.get("binding") or result["entry_group"]
    did, confirmation = result["domain_id"], result["confirmation"]
    with store._transaction(write=True) as conn:
        current = owner(store, conn, source, result)
        if result["scope_mode"] == "data_domain" and not current["binding"]:
            if not hierarchy:
                raise CatalogError("The verified DataDomain hierarchy is missing.")
            rev = current["revision"] + 1
            conn.execute("DELETE FROM editorial_hierarchy WHERE domain_id=?", (did,))
            conn.execute("INSERT INTO google_identities VALUES (?,?)", (did, result["uid"]))
            conn.execute("INSERT INTO google_hierarchy VALUES (?,?,?)", (did, *hierarchy))
            conn.execute("UPDATE domains SET binding=?, revision=?, status='draft' WHERE id=?", (target, rev, did))
            _log(conn, did, rev, "google-import", "Verified the Google binding for the published revision.")
        key = (did, target, "complete/" + confirmation)
        conn.execute("INSERT OR IGNORE INTO google_import_receipts VALUES (?,?,?,?)", (*key, json.dumps(result)))
        saved = conn.execute("SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?", key).fetchone()
        if {**json.loads(saved[0]), "mode": "published"} != result:
            raise CatalogError("Concurrent publication returned a different Google resource identity.")
        conn.execute("DELETE FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?",
                     (did, target, "pending-completion/" + confirmation))


class GoogleReadSession:
    def __init__(self, session):
        self.session = session

    def request(self, method, url, **kwargs):
        endpoint = urlsplit(url)
        if (method != "GET" or endpoint.scheme != "https"
                or endpoint.netloc not in {"bigquery.googleapis.com", "dataplex.googleapis.com", "cloudresourcemanager.googleapis.com"}):
            raise CatalogError("This operation only permits Google metadata and content reads.")
        return self.session.request(method, url, **kwargs)


def recover(store, staged, session):
    """Finish an interrupted local commit only after reading the same completed revision back from Google."""
    from .domain_google_import import google_request
    from .domain_google_restore import restore_google
    from .domains import DomainStore

    reads = GoogleReadSession(session)
    receipt = staged["receipt"]
    body, pin = _body(receipt)
    if receipt.get("completion") != pin:
        raise CatalogError("The staged publication does not match its completion digest.")
    step = marker_step(receipt["project"], body["tableReference"]["datasetId"])["verify"]
    remote = google_request(reads, step, missing=True)
    if remote is None:
        return None
    _check(remote, body, receipt["location"])
    with TemporaryDirectory(prefix="kc-completion-") as folder:
        scratch = DomainStore(Path(folder) / "scope.sqlite3")
        restore_google(scratch, receipt, session=reads)
        with scratch._transaction() as conn:
            hierarchy = conn.execute("SELECT canonical_binding,parent_binding FROM google_hierarchy WHERE domain_id=?",
                                     (receipt["domain_id"],)).fetchone()
    record(store, staged["source"], receipt, tuple(hierarchy) if hierarchy else None)
    return {**receipt, "mode": "previously_published"}


def publish(client, receipt):
    from . import domain_create
    from .domain_google_import import GoogleHttpError, google_request

    if not client.plan.get("completionMarker"):
        return
    body, pin = _body(receipt)
    receipt["completion"] = pin
    source = {key: client.domain[key] for key in ("id", "revision", "binding", "google_uid", "parent_id", "parent_binding")}
    client.receipt("pending-completion/" + receipt["confirmation"], json.dumps(
        {"source": source, "receipt": receipt}, ensure_ascii=False, sort_keys=True))
    step = client.plan["completionMarker"]
    url = step["verify"]["url"]
    remote = client.get(url, missing=True)
    if remote is None:
        # An editor can advance the workspace after the inspected immutable data was saved.
        # The marker certifies only that earlier revision. It cannot write editorial content.
        with client.store._transaction(write=True) as conn:
            owner(client.store, conn, client.domain, receipt)
            if not domain_create.can_create(client.store.path.parent, client.project, client.location):
                raise ValueError("Writes are disabled for this project and location.")
            reserve(conn, client.domain["id"], client.binding, client.dataset, receipt["confirmation"])
        try:
            google_request(client.session, {"method": "POST", "url": step["url"], "body": body})
        except GoogleHttpError as exc:
            if exc.status != 409:
                raise
        remote = client.get(url)
    _check(remote, body, receipt["location"])
