"""Read Dataplex scan metadata for one domain-owned BigQuery table."""

import json
import re
from contextlib import nullcontext

from . import domain_home, domain_provider
from .domain_google_import import google_request
from .domain_google_query import _published_receipt
from .domain_google_restore import _restore_google
from .domains import _revision
from .gcp import CatalogClient, CatalogError

TABLE = re.compile(rf"bigquery\.googleapis\.com/projects/({domain_provider._PROJECT})/datasets/[\w-]+/tables/[^/]+")
SCAN_ID = re.compile(r"[a-z][a-z0-9-]{0,61}[a-z0-9]|[a-z]")
HEADER = "name,uid,type,state,updateTime,data(resource),executionStatus(latestJobCreateTime,latestJobStartTime,latestJobEndTime)"
RESULT = "dataQualityResult(passed,score,rowCount),dataProfileResult(rowCount)"


def bound_table(store, domain_id, expected_revision, source_id):
    domain, references, _ = store._bound(domain_id, [source_id])
    _revision(domain, expected_revision)
    reference, = references
    parts = domain_provider._entry_parts(reference)
    table = TABLE.fullmatch(parts[4]) if parts[3] == "@bigquery" else None
    if table is None:
        raise ValueError("Choose a synchronized Google BigQuery table.")
    return domain, reference, parts[4], table[1], parts[2]


def _scan_header(row, client, target, expected_id, project_aliases):
    source = row.get("data") if isinstance(row, dict) else None
    if not isinstance(source, dict) or source.get("resource") != target:
        raise CatalogError("The scan does not identify the selected domain's table.")
    name, uid = row.get("name"), row.get("uid")
    parts = name.split("/") if isinstance(name, str) else []
    if (len(parts) != 6 or parts[::2] != ["projects", "locations", "dataScans"]
            or parts[3] != client.location or not SCAN_ID.fullmatch(parts[5])
            or (expected_id is not None and parts[5] != expected_id) or not isinstance(uid, str) or not uid):
        raise CatalogError("Google returned a scan outside the requested collection.")
    if parts[1] not in project_aliases:
        identity = google_request(client.session, {"method": "GET",
            "url": "https://cloudresourcemanager.googleapis.com/v1/projects/" + client.project})
        aliases = (identity.get("projectId"), identity.get("projectNumber"))
        if client.project not in aliases or parts[1] not in aliases:
            raise CatalogError("The scan project does not match the requested collection.")
        project_aliases.update(aliases)
    summary = {"name": name, "uid": uid, "scan_id": parts[5]}
    summary.update((k, row[k]) for k in ("type", "state", "updateTime") if isinstance(row.get(k), str))
    execution = row.get("executionStatus", {})
    if not isinstance(execution, dict):
        raise CatalogError("Google returned an invalid scan execution status.")
    times = ("latestJobCreateTime", "latestJobStartTime", "latestJobEndTime")
    summary["executionStatus"] = {k: execution[k] for k in times if isinstance(execution.get(k), str)}
    return summary


def _read_scans(client, target, scan_id, limit, page_token):
    collection = client.parent + "/dataScans"
    project_aliases = {client.project}
    if scan_id is None:
        data = client._request("GET", collection, params={
            "pageSize": limit, "pageToken": page_token, "filter": "data.resource=" + json.dumps(target, ensure_ascii=False),
            "fields": f"dataScans({HEADER}),nextPageToken,unreachable",
        })
        rows, token = data.get("dataScans", []), data.get("nextPageToken", "")
        if (not isinstance(rows, list) or len(rows) > limit or not isinstance(token, str)
                or (token and token == page_token) or data.get("unreachable", []) != []):
            raise CatalogError("Google returned an incomplete or invalid scan listing.")
        scans = [_scan_header(row, client, target, None, project_aliases) for row in rows]
        if len({scan["scan_id"] for scan in scans}) != len(scans):
            raise CatalogError("Google returned duplicate scan IDs in one page.")
    else:
        path = collection + "/" + scan_id
        basic = client._request("GET", path, params={"view": "BASIC", "fields": "name,uid,data(resource)"})
        original = _scan_header(basic, client, target, scan_id, project_aliases)
        data = client._request("GET", path, params={"view": "FULL", "fields": HEADER + "," + RESULT})
        summary = _scan_header(data, client, target, scan_id, project_aliases)
        if (summary["uid"], summary["name"]) != (original["uid"], original["name"]):
            raise CatalogError("The scan identity changed during the lookup.")
        for field, keys in (("dataQualityResult", ("passed", "rowCount", "score")), ("dataProfileResult", ("rowCount",))):
            result = data.get(field)
            if isinstance(result, dict):
                summary[field] = {k: result[k] for k in keys if isinstance(result.get(k), (str, bool, float, int))}
        scans, token = [summary], ""
    return {"scans": scans, "next_page_token": token or None, "scan_project": client.project,
            "scan_location": client.location, "origin": "google_dataplex_rest", "source_resource": target}


def read_google_data_scans(store, domain_id, expected_revision, *, source_id=None, scan_id=None, scan_project=None,
                           scan_location=None, limit=50, page_token="", session=None):
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("Choose a positive domain revision.")
    CatalogClient._page_size(limit, maximum=100)
    if not isinstance(page_token, str) or len(page_token) > 4096:
        raise ValueError("Choose a valid scan listing continuation token.")
    if scan_id is not None and (not isinstance(scan_id, str) or not SCAN_ID.fullmatch(scan_id) or page_token):
        raise ValueError("Choose a valid scan ID and omit the listing token.")
    if source_id is None:
        receipt, _ = _published_receipt(store, domain_id, expected_revision, None)
        project, location = domain_home.receipt_home(receipt)
    else:
        domain, reference, table_resource, project, location = bound_table(store, domain_id, expected_revision, source_id)
    project = project if scan_project is None else scan_project
    location = location if scan_location is None else scan_location
    with (domain_provider.google_session(project) if session is None else nullcontext(session)) as authorized:
        client = CatalogClient(project, location, session=authorized)
        if source_id is None:
            checked = _restore_google(store, receipt, session=authorized, editorial_table_only=True)
            target = checked["resource"]
        else:
            domain_provider._members(domain["binding"], [reference], authorized)
            target = "//" + table_resource
        result = _read_scans(client, target, scan_id, limit, page_token)
    return {**result, "domain_id": domain_id, "revision": expected_revision, "source_id": source_id,
            "target_kind": "synchronized_source" if source_id is not None else "editorial_snapshot_table"}
