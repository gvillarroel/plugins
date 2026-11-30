"""Publish a scoped editorial snapshot using a native Knowledge Catalog entry group."""

import json

from . import domain_google_entries as entries
from .domain_google_export import KC
from .domain_google_import import GoogleImport, rows_digest, wire_row
from .gcp import CatalogError


def group_plan(domain_id, revision, project, location, snapshot, dataset):
    name = entries.group_name(project, location, domain_id, revision, snapshot)
    if dataset != f"kc_{domain_id.replace('-', '_')}_r{revision}_{snapshot[:12]}":
        raise ValueError("The dataset must belong to the selected editorial revision.")
    parent = name.split("/entryGroups/", 1)[0]
    return {
        "name": name,
        "check": {"method": "GET", "url": KC + "/" + name},
        "entryType": parent + "/entryTypes/" + entries.KIND,
        "aspectType": parent + "/aspectTypes/" + entries.KIND,
    }


def verify_group_receipt(receipt, session):
    if receipt.get("scope_mode") != "entry_group" or any(
        receipt.get(field) for field in ("binding", "assignment", "uid", "assignment_uid")
    ):
        raise CatalogError("The receipt mixes different Google domain scopes.")
    fields = ("project", "location", "domain_id", "revision", "snapshot", "dataset",
              "entry_group", "entry_group_uid")
    if any(not receipt.get(field) for field in fields):
        raise CatalogError("The receipt lacks the native entry group identity.")
    return entries.verify_group(session, **{field: receipt[field] for field in fields})


class GoogleGroupImport(GoogleImport):
    def __init__(self, store, plan, files, project, location, session):
        self.store, self.plan, self.files = store, plan, files
        self.project, self.location, self.session = project, location, session
        self.domain = plan["sourceDomain"]
        self.binding = plan["targetEntryGroup"]["name"]
        self.dataset = plan["dedicatedDataset"]["create"]["body"]["datasetReference"]["datasetId"]

    def run(self):
        with self.store._transaction() as conn:
            self.current(conn)
        scope = dict(project=self.project, location=self.location, domain_id=self.domain["id"],
                     revision=self.domain["revision"], snapshot=self.plan["sha256"][:24], dataset=self.dataset)
        saved_uid = self.receipt("entry-group-uid")
        if saved_uid:
            entries.verify_group(self.session, **scope, entry_group=self.binding, entry_group_uid=saved_uid)
        else:
            created = entries.ensure_group(self.session, **scope)
            saved_uid = self.receipt("entry-group-uid", created["entry_group_uid"])

        self.ensure_dataset()
        urls = {name: self.table(name, step) for name, step in self.plan["tables"].items()}
        hashes = {}
        for name in urls:
            fields = json.loads(self.files[name + ".schema.json"])
            hashes[name] = rows_digest(wire_row(fields, json.loads(line))
                                       for line in self.files[name + ".ndjson"].splitlines())
        result = {
            **scope, "mode": "published", "scope_mode": "entry_group", "entry_group": self.binding,
            "entry_group_uid": saved_uid, "confirmation": self.plan["confirmation"],
            "dataset_created": self.receipt("dataset/" + self.dataset), "resource": self.plan["resource"],
            "editorial_content_version": self.plan["editorial_content_version"],
            "counts": {name: table["rows"] for name, table in self.plan["tables"].items()},
            "tables": urls, "row_sha256": hashes, "example": self.domain["example"],
        }
        if "published_projection" in self.plan:
            result["published_projection"] = self.plan["published_projection"]
        result["native_entries"] = entries.sync_native_entries(self.session, receipt=result)
        verify_group_receipt(result, self.session)
        self.ensure_dataset()
        with self.store._transaction(write=True) as conn:
            self.current(conn)
            key = (self.domain["id"], self.binding, "complete/" + result["confirmation"])
            conn.execute("INSERT OR IGNORE INTO google_import_receipts VALUES (?,?,?,?)",
                         (*key, json.dumps(result)))
            saved = conn.execute(
                "SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?", key
            ).fetchone()
            if json.loads(saved[0]) != result:
                raise CatalogError("Concurrent publication returned a different Google resource identity.")
        return result
