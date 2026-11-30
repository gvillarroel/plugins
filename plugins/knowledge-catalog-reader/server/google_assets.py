"""Inventory the Google table metadata of one verified editorial snapshot."""

import hashlib
import json
import unicodedata
from urllib.parse import quote, urlencode

from bigquery_target import TABLE
from google_content import _bounds, _scope
from google_directory import BIGQUERY


_PAGE_SIZE = 1000
_ROLES = {
    TABLE: ("editorial_content", "Approved records and pending changes, filterable by approval_status.", "content_status"),
    "editorial_history_v1": ("editorial_history", "Editorial decisions and their revision history.", "decision_history"),
    "documents": ("document_versions", "Source document versions, hashes and passage locators.", "not_asserted"),
    "items": ("inventory_items", "Domain items, references and evidence captured for the revision.", "not_asserted"),
    "ontologies": ("source_ontologies", "Source graphs, alignments and domain concepts grouped by topic.", "not_asserted"),
    "glossary_support_v1": ("glossary_support", "Reviewed glossary definitions, claims and supporting passages.", "not_asserted"),
    "published_ontology_v1": ("published_ontology", "Published ontology classes, witnessed relations and omissions.", "not_asserted"),
}
_ADDITIONAL = ("additional", "Additional BigQuery asset in this revision's dataset.", "not_asserted")


def _asset(row, snapshot, owners):
    ref = row.get("tableReference") if isinstance(row, dict) else None
    if not isinstance(ref, dict) or ref.get("projectId") not in owners or ref.get("datasetId") != snapshot["dataset"]:
        raise ValueError("BigQuery returned a table outside the selected snapshot dataset.")
    table, table_type = ref.get("tableId"), row.get("type")
    # Flexible BigQuery table names may contain Unicode letters, marks, dashes and spaces.
    if (not isinstance(table, str) or not table or table in {".", ".."}
            or any(c in "/\\?#%" or unicodedata.category(c).startswith("C") for c in table)
            or not isinstance(table_type, str) or not table_type):
        raise ValueError("BigQuery returned an invalid table name or type.")
    owner, dataset = ref["projectId"], ref["datasetId"]
    relative = f"projects/{owner}/datasets/{dataset}/tables/{quote(table, safe='')}"
    role, description, approval = _ROLES.get(table, _ADDITIONAL) if table_type == "TABLE" else _ADDITIONAL
    if table == "publication_receipt_v1" and table_type == "TABLE" and snapshot.get("completion_receipt"):
        role, description, approval = ("publication_receipt", "Verified publisher completion manifest for this revision.",
                                       "publication_completion")
    query = urlencode({"project": snapshot["project"], "p": owner, "d": dataset, "t": table, "page": "table"})
    asset = {"table_id": table, "table_type": table_type, "classification": role,
             "description": description, "approval_semantics": approval,
             "resource": "//bigquery.googleapis.com/" + relative,
             "table_reference": {"projectId": owner, "datasetId": dataset, "tableId": table},
             "metadata_endpoint": f"{BIGQUERY}/{relative}",
             "console_url": "https://console.cloud.google.com/bigquery?" + query}
    for native, field in (("creationTime", "creation_time_ms"), ("expirationTime", "expiration_time_ms")):
        if native in row:
            value = row[native]
            if type(value) not in (str, int) or not str(value).isascii() or not str(value).isdigit():
                raise ValueError("BigQuery returned an invalid table timestamp.")
            asset[field] = int(value)
    return asset


async def verified_dataset(api, snapshot, scope, *, return_metadata=False):
    owners = {snapshot["project"], snapshot.get("project_number")} - {None}
    url = f"{BIGQUERY}/projects/{scope['project']}/datasets/{snapshot['dataset']}"
    fields = "datasetReference,location,labels" + (",creationTime" if return_metadata else "")
    dataset = await api.get(url, params={"datasetView": "METADATA", "fields": fields})
    ref, labels = dataset.get("datasetReference"), dataset.get("labels")
    location = dataset.get("location")
    if (not isinstance(ref, dict) or ref.get("projectId") not in owners or ref.get("datasetId") != snapshot["dataset"]
            or not isinstance(location, str) or location.lower() != scope["location"] or not isinstance(labels, dict)
            or labels.get("kc_snapshot") != snapshot["snapshot"] or labels.get("kc_domain") != scope["domain_id"]
            or labels.get("kc_editorial") != "v1"):
        raise ValueError("BigQuery dataset metadata does not match the selected Google domain revision.")
    return dataset if return_metadata else (url, owners)


async def list_assets(api, snapshot, *, limit=25, offset=0):
    """Read dataset and table metadata. Data, table schemas and SQL jobs are never requested."""
    _bounds(limit, offset, 100)
    scope = _scope(snapshot)
    url, owners = await verified_dataset(api, snapshot, scope)

    params = {"maxResults": _PAGE_SIZE,
              "fields": "nextPageToken,totalItems,tables(tableReference,type,creationTime,expirationTime)"}
    assets, tokens, total = {}, set(), None
    while True:
        page = await api.get(url + "/tables", params=dict(params))
        rows = page.get("tables", [])
        if not isinstance(rows, list):
            raise ValueError("BigQuery returned an invalid table inventory.")
        for row in rows:
            asset = _asset(row, snapshot, owners)
            key = asset["table_id"]
            if key in assets:
                raise ValueError("BigQuery returned a duplicate table while listing the snapshot dataset. Retry the inventory.")
            assets[key] = asset
        if "totalItems" in page:
            reported = page["totalItems"]
            if type(reported) is not int or reported < 0 or (total is not None and total != reported):
                raise ValueError("The BigQuery table count changed during pagination. Retry the inventory.")
            total = reported
        token = page.get("nextPageToken", "")
        if not isinstance(token, str) or token in tokens:
            raise ValueError("BigQuery returned an inconsistent table continuation token.")
        if not token:
            break
        tokens.add(token)
        params["pageToken"] = token

    if total is not None and len(assets) != total:
        raise ValueError("BigQuery returned an incomplete table inventory. Retry the inventory.")
    keys = sorted(assets)
    inventory = hashlib.sha256(json.dumps([snapshot[k] for k in ("project", "location", "id", "revision", "snapshot", "dataset")],
                                          separators=(",", ":")).encode())
    for key in keys:
        row = assets[key]
        # tables.list already returned this metadata. Reconcile the visible order and identity across requests.
        inventory.update(json.dumps([key, row["table_type"], row.get("creation_time_ms"), row.get("expiration_time_ms")],
                                    ensure_ascii=False, separators=(",", ":")).encode())
    return {**scope, "origin": "google_bigquery_metadata", "assets": [assets[k] for k in keys[offset:offset + limit]],
            "inventory_fingerprint": inventory.hexdigest(),
            "total": len(keys), "limit": limit, "offset": offset,
            "next_offset": offset + limit if offset + limit < len(keys) else None}
