"""Restore a published snapshot into a new local domain using authenticated Google reads."""

import json
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import urlsplit

from . import domain_provider as google
from .domain_google_export import ASSESSMENT_SCHEMA, BQ, DOC_SCHEMA, ITEM_SCHEMA, KC, ONTOLOGY_SCHEMA
from .domain_google_import import google_request, google_rows, required, rows_digest
from .domain_semantics import _check_assessments, _check_hierarchy, _save_assessment
from .domains import ITEM_FIELDS, _id, _log, _string
from .gcp import CatalogError


def decode(fields, row):
    cells = row.get("f")
    if not isinstance(cells, list) or len(cells) != len(fields):
        raise CatalogError("BigQuery returned a row that does not match the schema.")
    result = {}
    for field, cell in zip(fields, cells, strict=True):
        value = cell["v"]
        if value is None:
            if field["mode"] != "NULLABLE":
                raise CatalogError("A required column is missing a value.")
        elif field["mode"] == "REPEATED":
            value = [decode(field["fields"], e["v"]) for e in value]
        elif field["type"] == "RECORD":
            value = decode(field["fields"], value)
        elif field["type"] == "INTEGER":
            value = int(value)
        elif field["type"] == "BOOLEAN":
            if value not in ("true", "false"):
                raise CatalogError("BigQuery returned an invalid Boolean value.")
            value = value == "true"
        elif field["type"] == "TIMESTAMP":
            value = (datetime(1970, 1, 1, tzinfo=UTC) + timedelta(microseconds=int(value))).isoformat()
        elif not isinstance(value, str):
            raise CatalogError("Expected a text value from BigQuery.")
        result[field["name"]] = value
    return result


def check_available(conn, domain_id, binding, uid):
    exists = conn.execute(
        "SELECT 1 FROM domains WHERE id=? OR binding=? UNION ALL SELECT 1 FROM google_identities WHERE uid=?",
        (domain_id, binding, uid),
    ).fetchone()
    if exists:
        raise ValueError(
            "This domain already exists in the workspace. Restore into a catalog that does not contain it."
        )


def restore_content(store, conn, domain_id, items, docs):
    keys = {(i["kind"], i["id"]): i for i in items}
    _check_assessments(keys)
    if len(keys) != len(items):
        raise CatalogError("The snapshot contains duplicate record IDs.")
    for row in sorted(items, key=lambda i: i["kind"] != "operator"):
        origin = row["origin"]
        if origin not in {"web", "semantic", "manual", "google"} or (
            origin == "web" and row["kind"] != "source"
        ):
            raise CatalogError("The record has an incompatible origin.")
        has_evidence = bool(row["evidence"])
        if has_evidence != (origin == "semantic"):
            raise CatalogError("The record’s origin is incompatible with its evidence.")
        store._save_item(conn, domain_id, {k: row[k] for k in ITEM_FIELDS}, origin=origin)
    versions, current = {}, set()
    for doc in docs:
        source = keys.get(("source", doc["source_id"]))
        if not source or source["origin"] != "web" or (doc["current"] and source["reference"] != doc["url"]):
            raise CatalogError("The document belongs to a different source.")
        locators = {p["locator"]: p["text"] for p in doc["passages"]}
        flat = "\n\n".join(p["text"] for p in doc["passages"])
        key = doc["source_id"], doc["sha256"]
        if (
            not locators
            or len(locators) != len(doc["passages"])
            or key in versions
            or sha256(flat.encode()).hexdigest() != doc["sha256"]
            or urlsplit(doc["url"]).scheme != "https"
        ):
            raise CatalogError("The document, its passages and the SHA-256 digest do not match.")
        versions[key] = (doc["url"], locators)
        if doc["current"]:
            if doc["source_id"] in current:
                raise CatalogError("The source has two current document versions.")
            current.add(doc["source_id"])
        conn.execute(
            "INSERT INTO domain_documents VALUES (?,?,'source',?,?,?,?,?,?,?,?,?)",
            (
                domain_id,
                doc["source_id"],
                doc["sha256"],
                doc["title"],
                doc["url"],
                doc["language"],
                doc["fetched_at"],
                json.dumps(doc["passages"], ensure_ascii=False),
                len(locators),
                len(flat),
                int(doc["current"]),
            ),
        )
    if current != {r["id"] for r in items if r["origin"] == "web"}:
        raise CatalogError("A document source is missing its current version.")
    planned = {}
    for key, row in keys.items():
        ev = row["evidence"]
        if not ev:
            continue
        kind, item_id = key
        version = versions.get((ev["source_id"], ev["sha256"]))
        if (
            not version
            or version[0] != ev["url"]
            or row["reference"] != ev["url"]
            or not ev["quote"]
            or ev["quote"] not in version[1].get(ev["locator"], "")
        ):
            raise CatalogError("The quotation does not occur in the specified passage and version.")
        relation, target = ev["relation"], ev["target_id"]
        if (
            kind not in {"ontology", "taxonomy", "glossary", "context"}
            or bool(relation) != bool(target)
            or (relation and {"ontology": "is_a", "taxonomy": "broader"}.get(kind) != relation)
        ):
            raise CatalogError("The declared relationship is incompatible with the category.")
        planned[key] = {"evidence": ev}
        conn.execute(
            "INSERT INTO semantic_evidence VALUES (?,?,?,?,?,?,?,?,?)",
            (
                domain_id,
                kind,
                item_id,
                ev["source_id"],
                ev["sha256"],
                ev["locator"],
                ev["quote"],
                relation,
                target,
            ),
        )
        if row.get("assessment"):
            _save_assessment(conn, domain_id, kind, item_id, row["assessment"])
    _check_hierarchy({}, planned)


def decode_ontology_rows(rows):
    grouped = {}
    for row in rows:
        section = row["section"]
        if section not in {"analysis", "model", "sources", "concepts", "mappings", "relations", "patterns"}:
            raise CatalogError("Unexpected topic ontology section.")
        records = grouped.setdefault(row["topic_id"], {}).setdefault(section, {})
        n = row["position"]
        if n < 0 or n in records:
            raise CatalogError("Duplicate or invalid topic ontology record position.")
        records[n] = json.loads(row["payload"])
    bundles = {}
    for topic, sections in grouped.items():
        for records in sections.values():
            if set(records) != set(range(len(records))):
                raise CatalogError("A topic ontology section is incomplete.")
        if len(sections.get("analysis", {})) != 1 or len(sections.get("model", {})) != 1:
            raise CatalogError("The ontology is missing its unique analysis or model header.")
        header, model = sections["analysis"][0], sections["model"][0]
        if header.get("topic_id") != topic:
            raise CatalogError("The ontology header belongs to a different topic.")
        def members(key):
            entries = sections.get(key, {})
            return [entries[i] for i in range(len(entries))]
        bundles[topic] = {**header, "model": {**model, **{k: members(k) for k in ("concepts", "mappings", "relations")}},
                          "sources": members("sources"), "patterns": members("patterns")}
    return bundles


def restore_google(store, receipt, *, session=None):
    return _restore_google(store,receipt,session=session)


def _restore_google(store, receipt, *, session=None, read_projection=False, read_content=False,
                    editorial_table_only=False, staging_index=False):
    from . import domain_google_completion as completion
    from . import domain_google_editorial as editorial
    from . import domain_google_projection as projection
    from . import domain_home

    read_content = read_content or editorial_table_only
    if staging_index and (not read_content or editorial_table_only or read_projection):
        raise ValueError("Staged reads are restricted to checking native index input.")
    if not isinstance(receipt, dict):
        raise ValueError("Provide the JSON publication receipt.")
    domain_id = _id(receipt.get("domain_id"))
    revision = receipt.get("revision")
    mode = receipt.get("scope_mode", "data_domain")
    if (
        type(revision) is not int
        or revision < 1
        or receipt.get("mode") not in {"published", "previously_published"}
    ):
        raise ValueError("Select a revision published to Google.")
    if mode == "data_domain":
        binding = google.validate_binding(receipt.get("binding"))
        project, location = binding.split("/")[1:4:2]
        uid = _string(receipt.get("uid"), "domain UID", 256, True)
        assignment_uid = _string(receipt.get("assignment_uid"), "binding UID", 256, True)
    elif mode == "entry_group":
        project, location = receipt.get("project"), receipt.get("location")
        if not isinstance(project, str) or not re.fullmatch(google._PROJECT,project) or not isinstance(location,str) or not re.fullmatch(google._LOCATION,location):
            raise ValueError("The entry group receipt has an invalid Google project or location.")
        binding, uid = "", ""
    else:
        raise ValueError("Unsupported Knowledge Catalog scope in receipt.")

    def check_target(conn):
        domain_home.check_reservation(conn, domain_id, project, location)
        if mode == "data_domain":
            check_available(conn, domain_id, binding, uid)
        elif conn.execute("SELECT 1 FROM domains WHERE id=?", (domain_id,)).fetchone():
            raise ValueError("This domain already exists in the workspace. Restore into a catalog that does not contain it.")

    if not read_content:
        with store._transaction() as conn:
            check_target(conn)
    session = session or google.google_session(project)

    def get(url):
        return google_request(session, {"method": "GET", "url": url})

    registered = get("https://cloudresourcemanager.googleapis.com/v1/projects/" + project)
    number = required(registered, "projectNumber")
    if not re.fullmatch(r"[0-9]+", number) or project not in {number, registered.get("projectId")}:
        raise CatalogError("Could not verify the Google project.")

    def canonical(name):
        return (
            name.replace("projects/" + project + "/", "projects/" + number + "/", 1)
            if isinstance(name, str)
            else ""
        )

    if mode == "entry_group":
        from .domain_google_group import verify_group_receipt

        stamp = receipt.get("snapshot")
        if not isinstance(stamp,str) or not re.fullmatch(r"[a-f0-9]{24}",stamp):
            raise ValueError("Invalid entry group snapshot in the receipt.")
        remote, assignment = {}, receipt.get("entry_group")
    else:
        domain_url = KC + "/" + binding
        remote = get(domain_url)
        if remote.get("uid") != uid or canonical(remote.get("name")) != canonical(binding):
            raise CatalogError("The domain UID does not match the receipt.")
        assignment = canonical(receipt.get("assignment"))
        match = re.fullmatch(re.escape(canonical(binding)) + r"/bindings/dataset-([a-f0-9]{24})", assignment)
        if not match:
            raise ValueError("The binding in the receipt belongs to a different domain.")
        stamp = match[1]
        assignment_url = domain_url + "/bindings/dataset-" + stamp
    expected_set = f"kc_{domain_id.replace('-', '_')}_r{revision}_{stamp[:12]}"
    resource = f"//bigquery.googleapis.com/projects/{project}/datasets/{expected_set}"
    if resource != receipt.get("resource") or (mode == "entry_group" and expected_set != receipt.get("dataset")):
        raise ValueError("The dataset in the receipt does not belong to the specified domain and revision.")
    ds_url = BQ + "/projects/" + project + "/datasets/" + expected_set

    includes_ontologies = "ontologies" in receipt.get("counts", {})
    includes_support = "glossary_support_v1" in receipt.get("counts",{})
    if any(("glossary_support_v1" in receipt.get(k,{}))!=includes_support for k in ("row_sha256","tables")):
        raise ValueError("The glossary attribution receipt is incomplete.")
    declared = "published_projection" in receipt
    has_editorial = "editorial_content_version" in receipt
    if any((name in receipt.get(k,{})) != has_editorial for k in ("counts","row_sha256","tables")
           for name in (editorial.TABLE,editorial.HISTORY)):
        raise ValueError("The editorial content declaration and receipt tables disagree.")
    if has_editorial and receipt["editorial_content_version"] != editorial.VERSION:
        raise ValueError("Unsupported editorial content version in receipt.")
    if not has_editorial and (read_content or mode == "entry_group"):
        raise ValueError("This legacy receipt has no editorial approval table. Synchronize the domain again.")
    if any((projection.TABLE in receipt.get(k,{})) != declared for k in ("counts","row_sha256","tables")):
        raise ValueError("The published projection declaration and receipt tables disagree.")
    if declared and (not isinstance(receipt["published_projection"],dict) or
                     receipt["published_projection"].get("version") != projection.VERSION):
        raise ValueError("Unsupported published ontology projection version.")

    def verify_scope():
        if mode == "entry_group":
            verify_group_receipt(receipt,session)
        else:
            domain = get(domain_url)
            linked = get(assignment_url)
            if (canonical(domain.get("name")) != canonical(binding) or domain.get("uid") != uid
                or linked.get("uid") != assignment_uid or canonical(linked.get("name")) != assignment
                or linked.get("resource") != resource):
                raise CatalogError("The domain or binding identity does not match the receipt.")
        ds = get(ds_url)
        if (
            ds.get("datasetReference") != {"projectId": project, "datasetId": expected_set}
            or required(ds, "creationTime") != receipt.get("dataset_created")
            or ds.get("location", "").lower() != location.lower()
            or ds.get("labels", {}).get("kc_domain") != domain_id
            or ds.get("labels", {}).get("kc_snapshot") != stamp
            or ds.get("labels", {}).get(completion.LABEL) != receipt.get("completion_protocol")
            or ds.get("labels", {}).get("kc_ontology") != ("v1" if includes_ontologies else None)
            or ds.get("labels",{}).get("kc_glossary_support") != ("v1" if includes_support else None)
            or ds.get("labels", {}).get("kc_projection") != (projection.VERSION if declared else None)
            or ds.get("labels", {}).get("kc_editorial") != (editorial.VERSION if has_editorial else None)
        ):
            raise CatalogError("The domain, binding or dataset identity does not match the receipt.")
        if receipt.get("completion_protocol") is not None:
            if receipt["completion_protocol"] != completion.VERSION:
                raise CatalogError("Unsupported Google publication completion protocol.")
            if not staging_index:
                completion.verify(get, receipt)

    verify_scope()
    rows = {}
    schemas = {"items": ITEM_SCHEMA, "documents": DOC_SCHEMA}
    if includes_ontologies:
        schemas["ontologies"] = ONTOLOGY_SCHEMA
    if includes_support:
        from .domain_google_export import GLOSSARY_SUPPORT_SCHEMA

        schemas["glossary_support_v1"] = GLOSSARY_SUPPORT_SCHEMA
    if declared:
        schemas[projection.TABLE] = projection.SCHEMA
    if has_editorial:
        schemas.update({editorial.TABLE: editorial.SCHEMA, editorial.HISTORY: editorial.HISTORY_SCHEMA})
    if read_content:
        schemas = {editorial.TABLE: editorial.SCHEMA}
    for name, fields in schemas.items():
        url = ds_url + "/tables/" + name
        table = get(url)
        if name == "items" and table.get("schema", {}).get("fields") == ASSESSMENT_SCHEMA:
            fields = ASSESSMENT_SCHEMA
        count = receipt.get("counts", {}).get(name)
        if (
            type(count) is not int
            or count < 0
            or str(count) != table.get("numRows")
            or table.get("type") != "TABLE"
            or table.get("schema", {}).get("fields") != fields
            or table.get("tableReference")
            != {"projectId": project, "datasetId": expected_set, "tableId": name}
        ):
            raise CatalogError("The BigQuery table does not match the receipt and schema.")
        if editorial_table_only:
            # The scan target is the live table itself; no editorial rows are needed for its identity.
            return {"resource": resource + "/tables/" + name, "project": project, "location": location}
        wire = list(google_rows(get, url, count))
        if rows_digest(wire) != receipt.get("row_sha256", {}).get(name):
            raise CatalogError("The row digest differs from the published revision.")
        rows[name] = [decode(fields, row) for row in wire]
        revision_field = "domain_revision" if name == projection.TABLE else "revision"
        if any(r["domain_id"] != domain_id or r[revision_field] != revision for r in rows[name]):
            raise CatalogError("The table contains rows from another domain or revision.")
    verify_scope()
    if has_editorial:
        editorial.validate_content(rows[editorial.TABLE],revision)
    if read_content:
        return {"rows": rows[editorial.TABLE], "origin": "verified_bigquery_table"}
    groups = editorial.read_history(rows[editorial.HISTORY]) if has_editorial else {}
    parent = remote.get("parentDataDomain", "")
    if parent:
        google.validate_binding(parent)
        actual_parent = get(KC + "/" + parent)
        if canonical(actual_parent.get("name")) != canonical(parent) or required(
            actual_parent, "uid"
        ) != receipt.get("parent_uid"):
            raise CatalogError("The parent domain UID does not match the publication.")
    with store._transaction(write=True) as conn:
        check_target(conn)
        parent_name = canonical(parent)
        if parent:
            row = conn.execute(
                "SELECT h.canonical_binding,g.uid FROM google_hierarchy h JOIN google_identities g USING(domain_id) "
                "WHERE h.canonical_binding IN (?,?) OR g.uid=?",
                (parent, parent_name, receipt["parent_uid"]),
            ).fetchone()
            if row:
                if row["uid"] != receipt["parent_uid"] or canonical(row["canonical_binding"]) != parent_name:
                    raise CatalogError("The local parent has a different identity from the published parent.")
                parent_name = row["canonical_binding"]
        if binding and conn.execute(
            "SELECT 1 FROM google_import_receipts WHERE step=? AND value<>?",
            ("restore-parent/" + canonical(binding), uid),
        ).fetchone():
            raise CatalogError("A restored subdomain identifies a different UID for this parent.")
        header = groups.get("domain",[{}])[0]
        domain_status = header.get("status","published")
        if domain_status not in {"requested","draft","reviewed","published"}:
            raise CatalogError("The snapshot has an unknown domain review status.")
        conn.execute(
            "INSERT INTO domains VALUES (?,?,?,?,?,?,?)",
            (
                domain_id,
                _string(header.get("title",remote.get("displayName")), "name", 200, True),
                _string(header.get("description",remote.get("description", "")), "description"),
                binding,
                revision,
                domain_status,
                receipt.get("example") is True,
            ),
        )
        domain_home.claim(conn, domain_id, project, location)
        if binding:
            conn.execute("INSERT INTO google_identities VALUES (?,?)", (domain_id, uid))
            conn.execute(
                "INSERT INTO google_hierarchy VALUES (?,?,?)", (domain_id, canonical(binding), parent_name)
            )
        if parent:
            conn.execute(
                "INSERT INTO google_import_receipts VALUES (?,?,?,?)",
                (domain_id, binding, "restore-parent/" + canonical(parent), receipt["parent_uid"]),
            )
        restore_content(store, conn, domain_id, rows["items"], rows["documents"])
        if includes_support:
            from .domain_glossary_support import restore_glossary_support

            restore_glossary_support(conn,domain_id,revision,rows["glossary_support_v1"])
        bundles = {}
        if includes_ontologies:
            from .domain_ontology import restore_ontology_models
            bundles = decode_ontology_rows(rows["ontologies"])
            restore_ontology_models(conn, domain_id, bundles)
        if declared or read_projection:
            manifest, published_rows = projection.project_snapshot(domain_id,revision,project,expected_set,bundles)
            if declared and (receipt["published_projection"] != manifest or
                             receipt["row_sha256"][projection.TABLE] != manifest["row_sha256"]):
                raise ValueError("The materialized projection differs from the verified editorial evidence.")
        if has_editorial:
            editorial.restore_history(conn,domain_id,revision,groups)
        if not conn.execute("SELECT 1 FROM history WHERE domain_id=? AND revision=?", (domain_id,revision)).fetchone():
            _log(conn, domain_id, revision, "restore-google", assignment)
        snapshot = store._snapshot(conn, domain_id)
        if has_editorial:
            actual = editorial.content_rows(conn,store,snapshot["domain"])
            def versions(records):
                return {(r["content_key"], r["approval_status"]): r for r in records}
            if versions(actual) != versions(rows[editorial.TABLE]):
                raise CatalogError("The restored approval values differ from the verified editorial content.")
        if domain_status == "published":
            snapshot["domain"]["published_revision"] = revision
        release = {k: snapshot[k] for k in ("domain", "items")}
        if has_editorial:
            release["content_review"] = snapshot["content_review"]
        if includes_support:
            from .domain_glossary_support import glossary_support_rows

            release["glossary_support"] = glossary_support_rows(conn,domain_id)
        if includes_ontologies:
            from .domain_ontology import current_ontology_models
            release["ontology_models"] = current_ontology_models(conn, domain_id)
        if domain_status == "published":
            conn.execute("INSERT INTO releases VALUES (?,?,?)",
                         (domain_id, revision, json.dumps(release, ensure_ascii=False)))
        if has_editorial:
            confirmation = receipt.get("confirmation")
            if not isinstance(confirmation,str) or not re.fullmatch(r"[a-f0-9]{64}",confirmation):
                raise CatalogError("The synchronized receipt has no valid confirmation digest.")
            conn.execute("INSERT INTO google_import_receipts VALUES (?,?,?,?)",
                         (domain_id,binding or assignment,"complete/"+confirmation,json.dumps(receipt)))
            if receipt.get("completion_protocol") == completion.VERSION:
                completion.reserve(conn, domain_id, binding or assignment, expected_set, confirmation)
    if read_projection:
        return {"origin":"verified_bigquery_table" if declared else "derived_from_verified_legacy_snapshot",
                "manifest":manifest,"rows":published_rows}
    return {
        "domain": snapshot["domain"],
        "mode": "restored",
        ("entry_group" if mode=="entry_group" else "assignment"): assignment,
        "documents": len(rows["documents"]),
        "items": len(rows["items"]),
    }
