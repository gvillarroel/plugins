"""Read a domain's registered Google snapshot and its editorial versions."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .domain_google_restore import _restore_google
from . import domain_home
from .domains import KINDS, DomainStore


def _published_receipt(store, domain_id, revision, receipt, *, required=True):
    from .domain_google_editorial import TABLE

    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive Google snapshot revision.")
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        binding, uid = domain["binding"], domain["google_uid"]
        if receipt is None:
            if domain["project"] is None and len(domain_home.registered_homes(conn, domain_id)) > 1:
                if not required:
                    return None, domain["revision"]
                raise ValueError("This domain has snapshots in several projects or locations. Select its home first.")
            found = conn.execute(
                "SELECT value FROM google_import_receipts WHERE domain_id=? AND step LIKE 'complete/%' "
                "AND json_extract(value,'$.editorial_content_version')='v1' "
                "AND (json_extract(value,'$.scope_mode')='entry_group' OR binding=?) "
                "AND (? IS NULL OR COALESCE(json_extract(value,'$.scope_mode'),'data_domain')='data_domain' "
                "OR (json_extract(value,'$.project')=? AND json_extract(value,'$.location')=?)) "
                "AND (? IS NULL OR json_extract(value,'$.revision')=?) "
                "ORDER BY json_extract(value,'$.revision') DESC,step",
                (domain_id, binding, domain["project"], domain["project"], domain["location"], revision, revision),
            )
            latest = found.fetchone()
            if latest is None:
                if not required:
                    return None, domain["revision"]
                requested = "" if revision is None else f" at revision {revision}"
                raise ValueError(f"No Google approval snapshot is registered for domain {domain_id}{requested}. "
                                 "Use domains import-google to synchronize that revision.")
            receipt = json.loads(latest["value"])
            for row in found:
                other = json.loads(row["value"])
                if other["revision"] != receipt["revision"]:
                    break
                if (other["row_sha256"][TABLE], other["resource"]) != (receipt["row_sha256"][TABLE], receipt["resource"]):
                    if not required:
                        return None, domain["revision"]
                    raise ValueError("Several Google snapshots share this revision. Select an exact receipt.")
        if not isinstance(receipt, dict) or receipt.get("domain_id") != domain_id:
            raise ValueError("The Google receipt must match the selected domain.")
        mode = receipt.get("scope_mode", "data_domain")
        scope = receipt.get("entry_group") if mode == "entry_group" else binding
        registered = conn.execute(
            "SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?",
            (domain_id, scope, "complete/" + str(receipt.get("confirmation"))),
        ).fetchone()
        if mode == "entry_group" and not registered:
            raise ValueError("The catalog entry group is not registered for this domain and snapshot.")
        if mode != "entry_group" and (mode != "data_domain" or not binding or not uid
                                      or (receipt.get("binding"), receipt.get("uid")) != (binding, uid)):
            raise ValueError("The receipt must match the selected domain and its registered Google identity.")
        if registered:
            canonical = json.loads(registered["value"])
            if any(canonical.get(k) != v for k, v in receipt.items() if k != "mode"):
                raise ValueError("The supplied receipt differs from the registered Google snapshot.")
            # Pin the registered scope and any subsequently verified native index.
            receipt = canonical
        domain_home.resolve(domain, *domain_home.receipt_home(receipt))
    if revision is not None and receipt.get("revision") != revision:
        raise ValueError("The Google receipt belongs to a different snapshot revision.")
    if receipt.get("editorial_content_version") != "v1" or TABLE not in receipt.get("counts", {}):
        raise ValueError("This Google snapshot predates persisted content approvals. Publish a new snapshot.")
    return receipt, domain["revision"]


def _verified_origin(receipt, rows, session, local_revision):
    from .domain_google_editorial import TABLE

    scope_mode = receipt.get("scope_mode", "data_domain")
    project, location = domain_home.receipt_home(receipt)
    identity = ("entry_group", "entry_group_uid") if scope_mode == "entry_group" else ("binding", "uid", "assignment")
    metadata = {
        "origin": "verified_bigquery_table",
        "domain_id": receipt["domain_id"],
        "revision": receipt["revision"],
        "local_revision": local_revision,
        "newer_local_revision": local_revision > receipt["revision"],
        "scope_mode": scope_mode,
        "project": project,
        "location": location,
        **{field: receipt[field] for field in identity},
        "dataset": receipt["resource"],
        "table": TABLE,
        "row_sha256": receipt["row_sha256"][TABLE],
    }
    names = {}
    if receipt.get("native_entries"):
        from .domain_google_entries import read_native_entries

        index = read_native_entries(session, receipt=receipt, verified_rows=rows)
        metadata["catalog_index"] = {key: index[key] for key in ("entry_group", "entry_group_uid", "verified_counts")}
        names = {(r["content_key"], r["approval_status"]): r["name"] for r in index["entries"]}
    return metadata, names


def read_google_domain_content(store, domain_id, expected_revision=None, receipt=None, *,
                               status="all", kind="all", change="all", content_key=None,
                               include_values=False, offset=0, limit=25, session=None):
    """Return a page of approval versions read from Google; a pending edit or deletion retains its approved side."""
    if (status not in ("all", "approved", "pending")
            or kind not in ("all", "definition", *KINDS, "analysis", "concept", "category", "relation")
            or change not in ("all", "added", "modified", "deleted")):
        raise ValueError("Unknown Google editorial content filter.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 100.")
    if type(include_values) is not bool or (content_key is not None and not isinstance(content_key, str)):
        raise ValueError("Use an optional text content key and a boolean include_values flag.")
    receipt, local_revision = _published_receipt(store, domain_id, expected_revision, receipt)
    info = _restore_google(None, receipt, session=session, read_content=True)
    origin, names = _verified_origin(receipt, info["rows"], session, local_revision)
    matches = []
    for row in info["rows"]:
        if status != "all" and row["approval_status"] != status:
            continue
        if kind not in ("all", row["category"]) and not (kind == "definition" and row["is_definition"]):
            continue
        if change != "all" and row["change"] != change:
            continue
        if content_key is None or row["content_key"] == content_key:
            matches.append(row)
    matches.sort(key=lambda r: (r["content_key"], r["approval_status"]))
    rows = []
    for row in matches[offset:offset + limit]:
        item = dict(row)
        if names:
            item["catalog_entry"] = names[(row["content_key"], row["approval_status"])]
        raw = item.pop("value_json")
        if include_values:
            item["value"] = json.loads(raw) if raw is not None else None
        rows.append(item)
    return {
        **origin, "rows": rows, "total": len(matches), "offset": offset,
        "limit": limit, "next_offset": offset + limit if offset + limit < len(matches) else None,
    }


def domain_report_from_source(store, domain_id, expected_revision=None, *, format="pdf",
                              approval_filter=None, source="workspace", receipt=None, session=None):
    from .domain_report import export_report

    if source == "workspace" and receipt is None:
        return export_report(store, domain_id, expected_revision, format=format, approval_filter=approval_filter)
    if source != "google":
        raise ValueError("Select source=google to export a report using a Google snapshot receipt.")
    receipt, local_revision = _published_receipt(store, domain_id, expected_revision, receipt)
    with TemporaryDirectory(prefix="kc-google-report-") as folder:
        scratch = DomainStore(Path(folder) / "snapshot.sqlite3")
        _restore_google(scratch, receipt, session=session)
        rows = None
        if receipt.get("native_entries"):
            from .domain_google_editorial import content_rows

            with scratch._transaction() as conn:
                rows = content_rows(conn, scratch, scratch._summary(conn, domain_id))
        origin, _ = _verified_origin(receipt, rows, session, local_revision)
        table = origin["dataset"] + "/tables/" + origin["table"]
        data, metadata = export_report(scratch, domain_id, receipt["revision"], format=format,
                                       approval_filter=approval_filter, google_table=table, google_location=origin["location"])
    return data, {**metadata, "source": "google", "google_snapshot": origin}
