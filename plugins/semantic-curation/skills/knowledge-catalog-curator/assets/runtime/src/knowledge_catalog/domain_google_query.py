"""Read a domain's registered Google snapshot and its editorial versions."""

import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from . import domain_home
from .domain_google_restore import _restore_google
from .domains import KINDS, DomainStore


class _NoPublication(ValueError):
    pass


class _AmbiguousPublication(ValueError):
    pass


def _publication_identity(receipt):
    from .domain_google_editorial import TABLE

    return (receipt.get("resource"), receipt.get("row_sha256", {}).get(TABLE),
            receipt.get("scope_mode", "data_domain"), receipt.get("binding"), receipt.get("uid"),
            receipt.get("assignment"), receipt.get("assignment_uid"),
            receipt.get("entry_group"), receipt.get("entry_group_uid"))


def _published_receipt(store, domain_id, revision, receipt, *, required=True, expected_confirmation=None):
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        try:
            result = _receipt_for_domain(conn, domain, revision, receipt, expected_confirmation)
        except (_NoPublication, _AmbiguousPublication):
            if required:
                raise
            result = None
        return result, domain["revision"]


def _receipt_for_domain(conn, domain, revision=None, receipt=None, expected_confirmation=None):
    from .domain_google_editorial import TABLE

    domain_id = domain["id"]
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive Google snapshot revision.")
    if expected_confirmation is not None and (not isinstance(expected_confirmation, str)
                                              or not re.fullmatch(r"[0-9a-f]{64}", expected_confirmation)):
        raise ValueError("Use the full confirmation digest from the registered Google publication.")
    binding, uid = domain["binding"], domain["google_uid"]
    registered_only = receipt is None or expected_confirmation is not None
    if receipt is None:
        if domain["project"] is None and len(domain_home.registered_homes(conn, domain_id)) > 1:
            raise _AmbiguousPublication("This domain has snapshots in several projects or locations. Select its home first.")
        found = conn.execute(
            "SELECT value FROM google_import_receipts WHERE domain_id=? AND step LIKE 'complete/%' "
            "AND json_extract(value,'$.editorial_content_version')='v1' "
            "AND (json_extract(value,'$.scope_mode')='entry_group' OR binding=?) "
            "AND (? IS NULL OR COALESCE(json_extract(value,'$.scope_mode'),'data_domain')='data_domain' "
            "OR (json_extract(value,'$.project')=? AND json_extract(value,'$.location')=?)) "
            "AND (? IS NULL OR json_extract(value,'$.revision')=?) "
            "AND (? IS NULL OR step='complete/' || ?) "
            "ORDER BY json_extract(value,'$.revision') DESC,step",
            (domain_id, binding, domain["project"], domain["project"], domain["location"], revision, revision,
             expected_confirmation, expected_confirmation),
        )
        latest = found.fetchone()
        if latest is None:
            if expected_confirmation is not None:
                raise _NoPublication("No registered snapshot matches this domain, revision and confirmation.")
            requested = "" if revision is None else f" at revision {revision}"
            raise _NoPublication(f"No Google approval snapshot is registered for domain {domain_id}{requested}. "
                             "Use domains import-google to synchronize that revision.")
        receipt = json.loads(latest["value"])
        for row in found:
            other = json.loads(row["value"])
            if other["revision"] != receipt["revision"]:
                break
            if _publication_identity(other) != _publication_identity(receipt):
                raise _AmbiguousPublication("Several Google snapshots share this revision. Select an exact receipt.")
    if not isinstance(receipt, dict) or receipt.get("domain_id") != domain_id:
        raise ValueError("The Google receipt must match the selected domain.")
    mode = receipt.get("scope_mode", "data_domain")
    scope = receipt.get("entry_group") if mode == "entry_group" else binding
    registered = conn.execute(
        "SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?",
        (domain_id, scope, "complete/" + str(receipt.get("confirmation"))),
    ).fetchone()
    if not registered and (mode == "entry_group" or registered_only):
        raise ValueError("The Google publication is not registered for this domain and scope.")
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
    if expected_confirmation is not None and receipt.get("confirmation") != expected_confirmation:
        raise ValueError("The Google receipt differs from the expected confirmation.")
    if receipt.get("editorial_content_version") != "v1" or TABLE not in receipt.get("counts", {}):
        raise ValueError("This Google snapshot predates persisted content approvals. Publish a new snapshot.")
    return receipt


def _storage_evidence(receipt, domain):
    from .domain_google_editorial import TABLE
    from .domain_google_entries import group_name

    project, location, published = domain["project"], domain["location"], receipt["revision"]
    mode = receipt.get("scope_mode", "data_domain")
    if (type(published) is not int or not 1 <= published <= domain["revision"]
            or receipt.get("mode") not in ("published", "previously_published")):
        raise ValueError("Invalid completion revision.")
    if mode == "entry_group":
        stamp = receipt["snapshot"]
        group = group_name(project, location, domain["id"], published, stamp)
        if receipt["entry_group"] != group or not receipt.get("entry_group_uid"):
            raise ValueError("Invalid registered entry group.")
    else:
        # Google can return a numeric project alias on the binding it created.
        parent = domain["binding"].split("/", 2)[2]
        assignment = re.fullmatch(rf"projects/(?:{re.escape(project)}|[0-9]+)/{re.escape(parent)}/bindings/dataset-([a-f0-9]{{24}})",
                                  receipt["assignment"])
        if not assignment or not receipt.get("assignment_uid"):
            raise ValueError("Invalid registered data domain binding.")
        stamp = assignment[1]
    dataset = f"kc_{domain['id'].replace('-', '_')}_r{published}_{stamp[:12]}"
    resource = f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}"
    digest, confirmation = receipt["row_sha256"][TABLE], receipt["confirmation"]
    if (receipt["resource"] != resource or (mode == "entry_group" and receipt.get("dataset") != dataset)
            or type(receipt["counts"][TABLE]) is not int or receipt["counts"][TABLE] < 0
            or not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[a-f0-9]{64}", confirmation)):
        raise ValueError("Invalid registered editorial table.")
    return dict(state="at_google_revision" if published == domain["revision"] else "local_ahead",
                google_revision=published, resource=resource, scope_mode=mode, editorial_row_sha256=digest,
                evidence="registered_publication_receipt", verification={
                    "tool": "read_google_domain_content", "arguments": {
                        "domain_id": domain["id"], "expected_revision": published,
                        "expected_confirmation": confirmation, "limit": 1}})


def with_storage(conn, domain):
    """Project the last registered completion in the workspace reader's own SQLite snapshot."""
    status = dict(state="unresolved", workspace_revision=domain["revision"], google_revision=None,
                  project=domain["project"], location=domain["location"], evidence=None,
                  resource=None, scope_mode=None, editorial_row_sha256=None, verification=None)
    header = {**domain, "storage": status}
    if domain["project"] is None:
        if len(domain_home.registered_homes(conn, domain["id"])) > 1:
            status["reason"] = "multiple_homes"
        else:
            status["state"] = "home_unassigned"
        return header
    try:
        evidence = _storage_evidence(_receipt_for_domain(conn, domain), domain)
    except _NoPublication:
        status["state"] = "workspace_only"
        return header
    except _AmbiguousPublication:
        status["reason"] = "multiple_publications"
        return header
    except (ValueError, TypeError, KeyError):
        status["reason"] = "invalid_completion"
        return header
    except sqlite3.OperationalError as exc:
        if "malformed json" not in str(exc).lower():
            raise
        status["reason"] = "invalid_completion"
        return header
    status.update(evidence)
    header["google_snapshot_revision"] = evidence["google_revision"]
    return header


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
                               include_values=False, offset=0, limit=25, session=None, expected_confirmation=None):
    """Return a page of approval versions read from Google; a pending edit or deletion retains its approved side."""
    if (status not in ("all", "approved", "pending")
            or kind not in ("all", "definition", *KINDS, "analysis", "concept", "category", "relation")
            or change not in ("all", "added", "modified", "deleted")):
        raise ValueError("Unknown Google editorial content filter.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 100.")
    if type(include_values) is not bool or (content_key is not None and not isinstance(content_key, str)):
        raise ValueError("Use an optional text content key and a boolean include_values flag.")
    receipt, local_revision = _published_receipt(store, domain_id, expected_revision, receipt,
                                                expected_confirmation=expected_confirmation)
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


@contextmanager
def _export_store(store, domain_id, expected_revision, source, receipt, session):
    """Restore the selected revision and keep its verified store alive throughout an export."""
    if source == "workspace" and receipt is None:
        yield store, expected_revision, None
        return
    if source != "google":
        raise ValueError("Select source=google to export using a Google snapshot receipt.")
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
        yield scratch, receipt["revision"], origin


def domain_report_from_source(store, domain_id, expected_revision=None, *, format="pdf",
                              approval_filter=None, source="workspace", receipt=None, session=None):
    from .domain_report import export_report

    with _export_store(store, domain_id, expected_revision, source, receipt, session) as (selected, revision, origin):
        if origin is None:
            return export_report(selected, domain_id, revision, format=format, approval_filter=approval_filter)
        data, metadata = export_report(selected, domain_id, revision, format=format, approval_filter=approval_filter,
                                       google_table=origin["dataset"] + "/tables/" + origin["table"],
                                       google_location=origin["location"])
    return data, {**metadata, "source": "google", "google_snapshot": origin}


def domain_ontology_from_source(store, domain_id, topic_id, expected_revision, *, include_documents=False,
                                source="workspace", receipt=None, session=None):
    from .domain_ontology_bundle import export_ontology_bundle

    with _export_store(store, domain_id, expected_revision, source, receipt, session) as (selected, revision, origin):
        data, info = export_ontology_bundle(selected, domain_id, topic_id, revision, include_documents, google_snapshot=origin)
    return data, {**info, "source": source, **({"google_snapshot": origin} if origin else {})}
