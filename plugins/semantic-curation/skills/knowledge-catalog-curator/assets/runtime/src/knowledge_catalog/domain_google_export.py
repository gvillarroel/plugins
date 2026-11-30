"""Prepare an offline Google import for a single revision and all of its cited document versions."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from . import domain_create
from .domain_provider import validate_binding
from .domains import _string

BQ = "https://bigquery.googleapis.com/bigquery/v2"
KC = "https://dataplex.googleapis.com/v1"


def _bytes(data, *, pretty=False):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2 if pretty else None) + "\n"
    ).encode()


def _column(name, type="STRING", mode="REQUIRED", fields=None):
    result = {"name": name, "type": type, "mode": mode}
    if fields:
        result["fields"] = fields
    return result


ITEM_SCHEMA = [
    _column("domain_id"),
    _column("revision", "INTEGER"),
    *(
        _column(k)
        for k in (
            "kind",
            "id",
            "title",
            "subtype",
            "description",
            "reference",
            "access",
            "operator_id",
            "origin",
        )
    ),
    _column(
        "evidence",
        "RECORD",
        "NULLABLE",
        [
            *(_column(k) for k in ("source_id", "sha256", "url", "locator", "quote")),
            _column("relation", mode="NULLABLE"),
            _column("target_id", mode="NULLABLE"),
        ],
    ),
]
ASSESSMENT_SCHEMA = ITEM_SCHEMA + [
    _column("assessment", "RECORD", "NULLABLE", [_column("subject_id"), _column("state")])
]
DOC_SCHEMA = [
    _column("domain_id"),
    _column("revision", "INTEGER"),
    *(_column(k) for k in ("source_id", "title", "url", "language", "sha256")),
    _column("fetched_at", "TIMESTAMP"),
    _column("current", "BOOLEAN"),
    _column("passages", "RECORD", "REPEATED", [_column("locator"), _column("text")]),
]
ONTOLOGY_SCHEMA = [
    _column("domain_id"), _column("revision", "INTEGER"), _column("topic_id"),
    _column("section"), _column("position", "INTEGER"), _column("payload"),
]
GLOSSARY_SUPPORT_SCHEMA = [
    _column("domain_id"),_column("revision","INTEGER"),_column("term_id"),_column("claim_id"),
    _column("reviewed_revision","INTEGER"),_column("reviewed_definition"),_column("definition_sha256"),_column("question"),
    _column("witnesses","RECORD","REPEATED",[_column(k) for k in ("domain_id","source_id","sha256","locator","quote")]),
]


def ontology_rows(common, bundles):
    """One independently queryable row for each source graph, alignment and domain concept."""
    result = []
    for topic_id, bundle in sorted(bundles.items()):
        def add(section, values):
            for n, value in enumerate(values):
                result.append({**common, "topic_id": topic_id, "section": section, "position": n,
                               "payload": json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))})

        model = bundle["model"]
        add("analysis", [{k: v for k, v in bundle.items() if k not in ("model", "sources", "patterns")}])
        add("model", [{k: v for k, v in model.items() if k not in ("concepts", "mappings", "relations")}])
        for key in ("concepts", "mappings", "relations"):
            add(key, model[key])
        add("sources", bundle["sources"])
        add("patterns", bundle.get("patterns", []))
    return result


def _rows(store, domain_id, *, include_ontologies=False, include_support=False, include_editorial=False):
    from .domain_glossary_support import glossary_support_rows
    from .domain_ontology import current_ontology_models, ontology_document_versions

    with store._transaction() as conn:
        snapshot = store._snapshot(conn, domain_id)
        domain = snapshot["domain"]
        common = {"domain_id": domain_id, "revision": domain["revision"]}
        items = []
        for item in snapshot["items"]:
            items.append({**common, **{f["name"]: item[f["name"]] for f in ASSESSMENT_SCHEMA if f["name"] in item}})
        docs = conn.execute(
            """SELECT d.* FROM domain_documents d WHERE d.domain_id=? ORDER BY d.source_id,d.sha256""",
            (domain_id,),
        )
        versions = {(d["source_id"], d["sha256"]): d for d in docs}
        support = glossary_support_rows(conn,domain_id)
        required = ontology_document_versions(conn,domain_id) | {
            (w["source_id"],w["sha256"]) for row in support for w in row["witnesses"]}
        for source_id, digest in required - versions.keys():
            doc = conn.execute("SELECT * FROM domain_documents WHERE domain_id=? AND source_id=? AND sha256=?",
                               (domain_id, source_id, digest)).fetchone()
            if not doc:
                raise ValueError("A semantic record refers to a missing version of a source document.")
            versions[source_id, digest] = doc
        documents = [
            {
                **common,
                **{k: d[k] for k in ("source_id", "title", "url", "language", "sha256", "fetched_at")},
                "current": bool(d["current"]),
                "passages": [{"locator": p["locator"], "text": p["text"]} for p in json.loads(d["passages"])],
            }
            for _, d in sorted(versions.items())
        ]
        result = (domain,items,documents)
        if include_ontologies:
            result += (ontology_rows(common,current_ontology_models(conn,domain_id)),)
        if include_support:
            result += ([{**common,**r} for r in support],)
        if include_editorial:
            from .domain_google_editorial import content_rows, history_rows

            result += (content_rows(conn, store, domain), history_rows(conn, domain))
        return result


def _request(method, url, body=None):
    return {"method": method, "url": url, **({"body": body} if body is not None else {})}


def _load(files, project, location, dataset, table, rows, schema, stamp):
    data = b"".join(_bytes(row) for row in rows)
    files[f"{table}.ndjson"] = data
    files[f"{table}.schema.json"] = _bytes(schema, pretty=True)
    target = {"projectId": project, "datasetId": dataset, "tableId": table}
    path = f"{BQ}/projects/{project}/datasets/{dataset}/tables"
    if not rows:
        return {
            "rows": 0,
            "create": _request("POST", path, {"tableReference": target, "schema": {"fields": schema}}),
            "verify": _request("GET", f"{path}/{table}"),
        }
    job_id = f"kc_{table}_{stamp}"
    job = {
        "jobReference": {"projectId": project, "location": location, "jobId": job_id},
        "configuration": {
            "load": {
                "destinationTable": target,
                "sourceFormat": "NEWLINE_DELIMITED_JSON",
                "schema": {"fields": schema},
                "createDisposition": "CREATE_IF_NEEDED",
                "writeDisposition": "WRITE_EMPTY",
                "maxBadRecords": 0,
            }
        },
    }
    files[f"{table}.job.json"] = _bytes(job, pretty=True)
    boundary = f"kc_upload_{stamp}"
    sep = b"--" + boundary.encode()
    files[f"{table}.multipart"] = b"\r\n".join(
        [
            sep,
            b"Content-Type: application/json; charset=UTF-8",
            b"",
            _bytes(job).rstrip(b"\n"),
            sep,
            b"Content-Type: application/octet-stream",
            b"",
            data,
            sep + b"--",
            b"",
        ]
    )
    return {
        "rows": len(rows),
        "load": {
            **_request(
                "POST",
                f"https://bigquery.googleapis.com/upload/bigquery/v2/projects/{project}/jobs?uploadType=multipart",
            ),
            "contentType": f'multipart/related; boundary="{boundary}"',
            "bodyFile": f"{table}.multipart",
        },
        "poll": _request("GET", f"{BQ}/projects/{project}/jobs/{job_id}?location={location}"),
        "verify": _request("GET", f"{path}/{table}"),
    }


def _registered_index_conflict(store, domain_id, revision, project, location, resource):
    """Check completed local receipts for the immutable native group of this domain revision."""
    from . import domain_home

    with store._transaction() as conn:
        rows = conn.execute(
            """SELECT value FROM google_import_receipts WHERE domain_id=? AND step LIKE 'complete/%'
               AND json_extract(value,'$.revision')=? AND json_extract(value,'$.resource')<>?
               AND json_type(value,'$.native_entries')='object' ORDER BY step""",
            (domain_id, revision, resource),
        )
        for row in rows:
            receipt = json.loads(row[0])
            if domain_home.receipt_home(receipt) == (project, location):
                return {
                    "resource": receipt["resource"],
                    "include_published_projection": "published_projection" in receipt,
                }
    return None


def google_package(store, domain_id, project=None, location=None, *, google_domain_id=None, owner_name=None,
                   include_published_projection=False, scope_mode="data_domain", native_entries=False):
    """Build the trusted REST requests and data bytes from one consistent local revision."""
    from . import domain_google_completion as completion
    from . import domain_google_editorial as editorial
    from . import domain_home

    domain, items, docs, ontologies, support, content, history = _rows(
        store, domain_id, include_ontologies=True, include_support=True, include_editorial=True)
    if scope_mode is None:
        if not domain.get("project") or not domain.get("location"):
            raise ValueError("Assign this domain a hosting project and location before synchronization.")
        scope_mode = "data_domain" if domain["binding"] else "entry_group"
    project, location = domain_home.resolve(domain, project, location)
    target_id = google_domain_id or (domain["binding"].rsplit("/", 1)[1] if domain["binding"] else domain_id)
    parent = f"projects/{project}/locations/{location}"
    binding = validate_binding(f"{parent}/dataDomains/{target_id}")
    if scope_mode not in {"data_domain", "entry_group"}:
        raise ValueError("Select data_domain or entry_group as the Google scope.")
    if scope_mode == "entry_group" and google_domain_id:
        raise ValueError("A Google DataDomain ID applies only to the data_domain scope.")
    if scope_mode == "data_domain" and domain["binding"] and binding != domain["binding"]:
        raise ValueError("The destination must match the Google domain already linked to this workspace.")
    if owner_name is not None:
        owner_name = _string(owner_name, "owner", 200, True)
    scope = binding if scope_mode == "data_domain" else {"entry_group": parent, "editorial_domain": domain_id}
    # The destination is already part of scope. Adding routing metadata to the
    # content hash would rename every immutable snapshot created by an older client.
    identity = [scope, {k: v for k, v in domain.items() if k not in {"project", "location"}}, items, docs]
    if ontologies:
        identity.append(ontologies)
    if support:
        identity.append({"glossary_support_v1":support})
    identity.append({editorial.TABLE: content, editorial.HISTORY: history})
    if include_published_projection:
        from . import domain_google_projection as projection

        identity.append({"published_projection":projection.VERSION})
    fingerprint = hashlib.sha256(_bytes(identity)).hexdigest()
    stamp = fingerprint[:24]
    dataset = f"kc_{domain_id.replace('-', '_')}_r{domain['revision']}_{stamp[:12]}"
    resource = f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}"
    ds = f"{BQ}/projects/{project}/datasets"
    remote = f"{KC}/{binding}"
    binding_id = f"dataset-{stamp}"
    bind = f"{remote}/bindings?dataDomainBindingId={binding_id}"
    files = {}
    item_schema = ASSESSMENT_SCHEMA if any(i.get("assessment") for i in items) else ITEM_SCHEMA
    tables = {
        name: _load(files, project, location, dataset, name, rows, schema, stamp)
        for name, rows, schema in (("items", items, item_schema), ("documents", docs, DOC_SCHEMA))
    }
    if ontologies:
        tables["ontologies"] = _load(files, project, location, dataset, "ontologies", ontologies, ONTOLOGY_SCHEMA, stamp)
    if support:
        tables["glossary_support_v1"] = _load(files,project,location,dataset,"glossary_support_v1",support,GLOSSARY_SUPPORT_SCHEMA,stamp)
    for name, rows, schema in ((editorial.TABLE, content, editorial.SCHEMA), (editorial.HISTORY, history, editorial.HISTORY_SCHEMA)):
        tables[name] = _load(files, project, location, dataset, name, rows, schema, stamp)
    if include_published_projection:
        from .domain_google_restore import decode_ontology_rows

        manifest, projected = projection.project_snapshot(domain_id,domain["revision"],project,dataset,
                                                          decode_ontology_rows(ontologies))
        tables[projection.TABLE] = _load(files,project,location,dataset,projection.TABLE,projected,projection.SCHEMA,stamp)
    domain_body = {
        "displayName": domain["title"],
        "description": domain["description"],
        "labels": {"kc_domain": domain_id},
        "contacts": {
            "identities": [
                {"contactName": owner_name or "<actual owner name>", "contactRole": "owner"}
            ]
        },
    }
    if scope_mode == "data_domain" and (domain["parent_binding"] or domain["parent_id"]):
        registered_parent = store.open_domain(domain["parent_id"])["domain"] if domain["parent_id"] else {}
        domain_body["parentDataDomain"] = (
            domain["parent_binding"]
            or registered_parent.get("binding")
            or validate_binding(
                f"projects/{registered_parent.get('project') or project}/locations/"
                f"{registered_parent.get('location') or location}/dataDomains/{domain['parent_id']}"
            )
        )
    plan = {
        "mode": "offline",
        "scopeMode": scope_mode,
        "nativeEntries": scope_mode == "entry_group" or bool(native_entries),
        "sourceDomain": domain,
        "destination": {"project": project, "location": location},
        "editorial_content_version": editorial.VERSION,
        "sha256": fingerprint,
        "gates": {
            "currentRevisionPublished": domain["status"] == "published"
            and domain["published_revision"] == domain["revision"],
            "projectAndLocationWriteEnabled": domain_create.can_create(store.path.parent, project, location),
            "ownerContactProvided": bool(owner_name),
            "verifiedLocalGoogleUid": domain["google_uid"] or None,
        },
        "targetDomain": {
            "check": _request("GET", remote),
            "validateCreateOnly": _request(
                "POST", f"{KC}/{parent}/dataDomains?dataDomainId={target_id}&validateOnly=true", domain_body
            ),
            "createIfMissing": _request(
                "POST", f"{KC}/{parent}/dataDomains?dataDomainId={target_id}", domain_body
            ),
        },
        "dedicatedDataset": {
            "preflight": _request("GET", f"{ds}/{dataset}"),
            "create": _request(
                "POST",
                ds,
                {
                    "datasetReference": {"projectId": project, "datasetId": dataset},
                    "location": location,
                    "labels": {"kc_domain": domain_id, "kc_snapshot": stamp, "kc_editorial": editorial.VERSION,
                               **({"kc_ontology": "v1"} if ontologies else {}),
                               **({"kc_glossary_support":"v1"} if support else {}),
                               **({"kc_projection": projection.VERSION} if include_published_projection else {})},
                },
            ),
        },
        "tables": tables,
        "dataDomainBinding": {
            "resource": resource,
            "validate": _request("POST", bind + "&validateOnly=true", {"resource": resource}),
            "create": _request("POST", bind, {"resource": resource}),
            "verify": _request("GET", f"{remote}/bindings/{binding_id}"),
        },
    }
    if scope_mode == "entry_group":
        from .domain_google_group import group_plan

        plan["targetEntryGroup"] = group_plan(domain_id,domain["revision"],project,location,stamp,dataset)
        plan.pop("targetDomain")
        plan.pop("dataDomainBinding")
        plan["gates"].pop("ownerContactProvided")
        plan["gates"].pop("verifiedLocalGoogleUid")
    target = plan["targetEntryGroup"]["name"] if scope_mode == "entry_group" else binding
    if completion.planned(store, domain_id, target, dataset, resource):
        plan["completionMarker"] = completion.marker_step(project, dataset)
        plan["dedicatedDataset"]["create"]["body"]["labels"][completion.LABEL] = completion.VERSION
    if plan["nativeEntries"]:
        conflict = _registered_index_conflict(store, domain_id, domain["revision"], project, location, resource)
        if conflict:
            plan["gates"]["nativeIndexConflict"] = conflict
    plan["resource"] = resource
    if include_published_projection:
        plan["published_projection"] = manifest
    plan["confirmation"] = hashlib.sha256(
        _bytes(
            {
                "content": fingerprint,
                "scope": scope_mode,
                "native_entries": plan["nativeEntries"],
                "domain": plan.get("targetDomain") or plan["targetEntryGroup"],
                "dataset": plan["dedicatedDataset"],
                "tables": plan["tables"],
                "assignment": plan.get("dataDomainBinding"),
                **({"completion_marker":plan["completionMarker"]} if "completionMarker" in plan else {}),
                **({"published_projection":manifest} if include_published_projection else {}),
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
            }
        )
    ).hexdigest()
    if "completionMarker" in plan:
        with store._transaction() as conn:
            existing = completion.reserved(conn, domain_id, target, dataset)
        if existing and existing != plan["confirmation"]:
            plan["gates"]["completionConflict"] = {"resource": resource, "original_confirmation": existing}
    return plan, files


def export_google(store, domain_id, project=None, location=None, output=None, *, google_domain_id=None, owner_name=None,
                  include_published_projection=False, scope_mode="data_domain", native_entries=False):
    """Generate a ZIP atomically under a new filename. All operations in its plan are offline descriptions."""
    if output is None:
        raise ValueError("Select an output ZIP for the Google publication plan.")
    plan, files = google_package(
        store, domain_id, project, location, google_domain_id=google_domain_id, owner_name=owner_name,
        include_published_projection=include_published_projection, scope_mode=scope_mode, native_entries=native_entries,
    )
    scope_mode = plan["scopeMode"]
    files["plan.json"] = _bytes(plan, pretty=True)
    guide = GROUP_GUIDE if scope_mode == "entry_group" else GUIDE
    if "completionMarker" in plan:
        guide += COMPLETION_GUIDE
    if native_entries and scope_mode == "data_domain":
        guide += "\nThis plan includes the native editorial entry index. Apply it with `--native-entries`.\n"
    files["README.md"] = (guide + (PROJECTION_GUIDE if include_published_projection else "")).encode()
    output = Path(output).expanduser().absolute()
    output.parent.mkdir(exist_ok=True, parents=True)
    # Same-volume hard linking provides exclusive, atomic publication on both Windows and POSIX.
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".kc-export-", delete=False) as staged:
        temporary = Path(staged.name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "file": str(output),
        "editorial_domain": domain_id,
        "revision": plan["sourceDomain"]["revision"],
        "mode": "offline",
        **plan["destination"],
        "items": plan["tables"]["items"]["rows"],
        "document_versions": plan["tables"]["documents"]["rows"],
        "scope_mode": scope_mode,
        "target": plan["targetEntryGroup"]["name"] if scope_mode == "entry_group" else plan["targetDomain"]["check"]["url"].removeprefix(KC + "/"),
        "proposed_dataset": plan["dedicatedDataset"]["create"]["body"]["datasetReference"]["datasetId"],
        "confirmation": plan["confirmation"],
        "gates": plan["gates"],
        **({"planned_projection":plan["published_projection"]} if include_published_projection else {}),
    }


GROUP_GUIDE = """# Synchronize a domain through a Knowledge Catalog entry group

The plan identifies the dedicated entry group, dataset and editorial revision. Verify those three destinations
before applying the confirmation with `kc domains import-google --scope-mode entry_group`. Each revision has a
dedicated group and a dedicated BigQuery dataset. The receipt records the Google group UID and dataset creation
time. The editorial content table contains approved and pending values. The history table preserves approval
decisions and archived values for restoration. Keep the receipt to verify or restore this revision.
"""

COMPLETION_GUIDE = """
## Check that publication finished

The dataset and any native editorial entry group carry the label `kc_completion=v1` from creation.
After verifying the data tables and any native index, the writer creates the empty BigQuery table
`publication_receipt_v1`. Its description contains the domain, hosting project and location, revision,
Google scope UIDs, editorial ledger, row counts and SHA-256 digests for this publication. The local
receipt pins this metadata by its SHA-256. Google returns the evidence with one `tables.get` request.
Creating the marker uses `bigquery.tables.create`. Inspecting it uses `bigquery.tables.get`.

An absent marker on a labeled revision means that publication is incomplete. A denied marker lookup
leaves its status unknown. A retry with the original confirmation can recover an already completed
revision after a connection loss. Use the original publication options when retrying. Earlier revisions
use their registered receipts and Google scope and table checks. See the [table creation method](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/tables/insert)
and the [table metadata method](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/tables/get).

After an interrupted publication, open the domain and select a candidate in
`storage.publication_recovery`. The `recover_google_publication` action carries the exact domain,
hosting project, location, revision, scope UID and confirmation. It reads the marker and verifies
the published tables and catalog scope before recording the receipt in the workspace. Reading the
table rows requires `bigquery.tables.getData`. The result is `recovered` when Google verifies the
snapshot, `already_recorded` for an existing local receipt, or `incomplete` when the marker is absent.
"""

PROJECTION_GUIDE = """
## Optional published ontology table

This plan includes `published_ontology_v1` with published classes, witnessed relations and editorial omissions.
Use `kc domains import-google --include-published-projection` with the same domain, destination, owner and
confirmation. The confirmed writer verifies the uploaded table and records its version and digest in the receipt.
Use `kc domains read-google-projection` or the MCP tool `read_google_published_ontology` to read a specific
domain, revision, topic and topic revision. The graph layer returns endpoints of the selected page of arrows.
"""


GUIDE = """# Import a domain revision into Google Cloud

The ZIP contains the proposed destinations and REST requests in `plan.json`. Each NDJSON file stores one UTF-8 record per line. Each sourced class, category and term identifies a document version by its SHA-256 digest, passage locator and quotation. The documents table preserves the cited passages when a newer version of a source is captured.

1. Verify the domain, revision, owner and destination in the plan. Check the operator's authorization, the current revision and the `projectAndLocationWriteEnabled` gate. Draft and published snapshots keep their per-record approval states. Query `editorial_content_v1` by `domain_id`, `revision` and `approval_status`. A proposed edit or deletion preserves the last approved version alongside its pending row. The `editorial_history_v1` table supports restoring the approval decisions. Prepare a new plan if the revision changes. Use the configured gcloud identity for REST calls.
2. Read `targetDomain.check`. For an existing domain, compare its UID with its local binding or creation receipt. For a new domain, verify the owner and parent. A 404 means the domain is absent. A 403 leaves its existence unresolved. In that case a confirmed plan permits validating the create-only request and then requesting the exact ID. Stop on a 409 conflict. Before loading any data, read the created domain and verify its UID against the successful creation operation.
3. Check the dedicated dataset before creating it. A new dataset requires a 404 followed by successful creation. Stop on a conflict. To resume, compare the project, location, dataset ID, creation time and labels with the original creation receipt. Each domain revision has a dedicated dataset.
4. For each nonempty table, send the exact multipart bytes to the load URL, using the plan's Content-Type and the operator's bearer token. An empty table uses `tables.insert`. On a retry, look up the job ID and verify its destination. Wait for DONE and inspect errorResult. Verify the schema and row count with `tables.get` and the location with `datasets.get`.
5. The dataset owner grants the required IAM permissions to the domain principal on that dataset. Check the role and resource scope. Run `dataDomainBinding.validate`, inspect its operation, then run `create` and wait for completion. Verify that the resulting binding names the exact dataset. On a conflict, check the original receipt and resource name.

The CLI performs this sequence with `kc domains import-google`. Omit `--confirm` to preview the plan. When applying an approved plan, use its exact confirmation digest and save the resulting JSON receipt. To recover this revision in another workspace, run `kc --home DIRECTORY domains restore-google --receipt receipt.json`.

## Google Cloud documentation

- [Multipart job configuration and data upload](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/insert)
- [Create a dataset](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/insert)
- [Create domains and subdomains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-create)
- [Authorize resources for a domain](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-resources)
- [Validate and create a dataset binding](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains.bindings/create)
"""
