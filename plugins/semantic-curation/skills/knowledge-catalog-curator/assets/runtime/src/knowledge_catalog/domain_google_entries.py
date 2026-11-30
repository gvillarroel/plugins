"""Index one immutable editorial snapshot with native Google Knowledge Catalog entries.

Both the revision-scoped BigQuery table and the native catalog store the full
editorial values. Large values span deterministic child entries inside the
same group. Entry groups and datasets retain their independent IAM policies.
"""

import base64
import gzip
import hashlib
import json
import re
import time
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from . import domain_google_completion as completion
from .domain_google_export import KC
from .domain_google_import import GoogleHttpError, google_request, required, rows_digest, wire_row
from .domain_provider import google_session, validate_binding
from .domains import _id
from .gcp import CatalogError

TABLE = "editorial_content_v1"
KIND = "kc-editorial-record-v1"
MANAGED = {"kc_managed": "semantic-curation", "kc_schema": "editorial-v1"}


def _get(session, name, *, missing=False, params=None):
    url = KC + "/" + name
    if params:
        url += "?" + urlencode(params)
    return google_request(session, {"method": "GET", "url": url}, missing=missing)


def group_name(project, location, domain_id, revision, snapshot):
    """Plan the exact Google resource name without accessing credentials or Google."""
    _id(domain_id)
    validate_binding(f"projects/{project}/locations/{location}/dataDomains/{domain_id}")
    if type(revision) is not int or revision < 1 or not re.fullmatch(r"[a-f0-9]{24}", snapshot or ""):
        raise ValueError("Specify a positive editorial revision and the 24-character snapshot fingerprint.")
    suffix = hashlib.sha256(f"{domain_id}/{revision}".encode()).hexdigest()[:20]
    return f"projects/{project}/locations/{location}/entryGroups/kc-{domain_id[:24].rstrip('-')}-r{revision}-{suffix}"


class _Scope:
    def __init__(self, session, project, location, domain_id, revision, snapshot, dataset, completion_protocol=None):
        self.group = group_name(project, location, domain_id, revision, snapshot)
        if dataset != f"kc_{domain_id.replace('-', '_')}_r{revision}_{snapshot[:12]}":
            raise ValueError("The dataset does not match the domain, revision and fingerprint.")
        reg = google_request(
            session,
            {"method": "GET", "url": "https://cloudresourcemanager.googleapis.com/v1/projects/" + project},
        )
        number = required(reg, "projectNumber")
        if not number.isdigit() or project not in {number, reg.get("projectId")}:
            raise CatalogError("Google returned an unexpected project identity.")
        self.project = project
        self.number = number
        self.location = location
        self.parent = f"projects/{project}/locations/{location}"
        self.labels = {
            **MANAGED,
            "kc_domain": domain_id,
            "kc_revision": str(revision),
            "kc_snapshot": snapshot,
        }
        if completion_protocol is not None:
            if completion_protocol != completion.VERSION:
                raise CatalogError("Unsupported Google publication completion protocol.")
            self.labels[completion.LABEL] = completion_protocol
        self.table = f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}/tables/{TABLE}"
        self.entry_type = self.parent + "/entryTypes/" + KIND
        self.aspect_type = self.parent + "/aspectTypes/" + KIND
        self.aspect_key = f"{number}.{location}.{KIND}"
        self.session = session

    def canonical(self, name):
        if isinstance(name, str) and name.startswith(f"projects/{self.project}/"):
            return f"projects/{self.number}/" + name.split("/", 2)[2]
        return name

    def resource(self, name, body, *, create):
        actual = _get(self.session, name, missing=True)
        if actual is None and create:
            coll, identifier = name.rsplit("/", 1)
            id_arg = {
                "entryGroups": "entryGroupId",
                "entryTypes": "entryTypeId",
                "aspectTypes": "aspectTypeId",
            }[coll.rsplit("/", 1)[1]]
            url = KC + "/" + coll + "?" + urlencode({id_arg: identifier})
            try:
                operation = google_request(self.session, {"method": "POST", "url": url, "body": body})
                op_name = self.canonical(operation.get("name"))
                if not re.fullmatch(
                    re.escape(self.canonical(self.parent)) + r"/operations/[a-zA-Z0-9_-]+", op_name or ""
                ):
                    raise CatalogError("Google returned an operation outside the catalog scope.")
                deadline = time.monotonic() + 90
                while not operation.get("done"):
                    if time.monotonic() >= deadline:
                        raise CatalogError("Catalog resource creation is pending. Retry this same snapshot.")
                    time.sleep(0.75)
                    operation = _get(self.session, op_name)
                if operation.get("error") and operation["error"].get("code") != 6:
                    raise CatalogError(
                        f"Google could not create catalog resource {name}: {operation['error'].get('message', '')}"
                    )
            except GoogleHttpError as exc:
                if exc.status != 409:
                    raise
            actual = _get(self.session, name)
        return self.check_resource(name, actual, body["labels"])

    def check_resource(self, name, actual, labels):
        if not actual or self.canonical(actual.get("name")) != self.canonical(name):
            raise CatalogError(
                "The expected native catalog resource is missing or belongs to a different scope."
            )
        if (any(actual.get("labels", {}).get(k) != v for k, v in labels.items())
                or (name == self.group and actual.get("labels", {}).get(completion.LABEL) != labels.get(completion.LABEL))):
            raise CatalogError(f"Refusing to use a foreign or differently versioned catalog resource: {name}")
        return actual

    def group_identity(self, *, create):
        actual = self.resource(
            self.group,
            {
                "displayName": f"{self.labels['kc_domain']} · revision {self.labels['kc_revision']}",
                "labels": self.labels,
            },
            create=create,
        )
        return {"entry_group": self.canonical(actual["name"]), "entry_group_uid": required(actual, "uid")}


def ensure_group(session, *, project, location, domain_id, revision, snapshot, dataset, completion_protocol=None):
    """Create or verify only the deterministically named group for this immutable snapshot."""
    scope = _Scope(session, project, location, domain_id, revision, snapshot, dataset, completion_protocol)
    return scope.group_identity(create=True)


def check_index_available(session, *, project, location, domain_id, revision, snapshot, dataset, completion_protocol=None):
    """Check for an occupied index before writing a DataDomain or its dedicated dataset."""
    scope = _Scope(session, project, location, domain_id, revision, snapshot, dataset, completion_protocol)
    existing = _get(session, scope.group, missing=True)
    if existing is not None:
        scope.check_resource(scope.group, existing, scope.labels)
        required(existing, "uid")


def verify_group(
    session, *, project, location, domain_id, revision, snapshot, dataset, entry_group, entry_group_uid, completion_protocol=None
):
    """Read the native resource and check its identity and all ownership labels against the receipt."""
    scope = _Scope(session, project, location, domain_id, revision, snapshot, dataset, completion_protocol)
    actual = scope.group_identity(create=False)
    if actual != {"entry_group": scope.canonical(entry_group), "entry_group_uid": entry_group_uid}:
        raise CatalogError("The native entry group has a different Google UID or name than the receipt.")
    return actual


_FIELDS = (
    ("domain_id", "string"),
    ("domain_resource", "string"),
    ("domain_uid", "string"),
    ("revision", "int"),
    ("content_key", "string"),
    ("approval_status", "string"),
    ("category", "string"),
    ("label", "string"),
    ("description", "string"),
    ("change", "string"),
    ("content_sha256", "string"),
    ("approved_revision", "int"),
    ("is_definition", "bool"),
    ("is_context", "bool"),
    ("table_resource", "string"),
    ("value_encoding", "string"),
    ("value_data", "string"),
    ("value_sha256", "string"),
)
# Allow room for the protobuf Struct/field encoding under the documented 120 KB limit.
ASPECT_BUDGET = 110_000
PART_BYTES = 64 * 1024


def _schema():
    return {
        "name": "editorial_record",
        "type": "record",
        "recordFields": [
            {"name": name, "type": kind, "index": i} for i, (name, kind) in enumerate(_FIELDS, 1)
        ],
    }


def _types(scope, create):
    aspect = scope.resource(
        scope.aspect_type,
        {"displayName": "Editorial record metadata", "metadataTemplate": _schema(), "labels": MANAGED},
        create=create,
    )
    if aspect.get("metadataTemplate") != _schema():
        raise CatalogError("The shared editorial aspect type does not match its versioned schema.")
    entry = scope.resource(
        scope.entry_type,
        {
            "displayName": "Editorial record",
            "requiredAspects": [{"type": scope.aspect_type}],
            "labels": MANAGED,
        },
        create=create,
    )
    required_types = [scope.canonical(a.get("type")) for a in entry.get("requiredAspects", [])]
    if required_types != [scope.canonical(scope.aspect_type)]:
        raise CatalogError("The shared editorial entry type requires a different aspect.")


def _scope_from_receipt(session, receipt):
    if receipt.get("scope_mode") == "entry_group":
        project, location, stamp = (receipt[k] for k in ("project", "location", "snapshot"))
        dataset = receipt["dataset"]
    else:
        binding = validate_binding(receipt["binding"])
        project, location = binding.split("/")[1:4:2]
        match = re.search(r"/bindings/dataset-([a-f0-9]{24})$", receipt["assignment"])
        if not match:
            raise ValueError("Select a receipt with a dedicated Google dataset assignment.")
        stamp = match[1]
        dataset = receipt["resource"].split("/")[-1]
    scope = _Scope(
        session or google_session(project),
        project,
        location,
        receipt["domain_id"],
        receipt["revision"],
        stamp,
        dataset,
        receipt.get("completion_protocol"),
    )
    if scope.table.rsplit("/tables/", 1)[0] != receipt.get("resource"):
        raise CatalogError("The BigQuery resource is outside the selected domain.")
    return scope


def _verified_rows(scope, receipt, *, staging_index=False):
    from .domain_google_restore import _restore_google

    return _restore_google(None, receipt, session=scope.session, read_content=True, staging_index=staging_index)["rows"]


def _size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _aspect(row, table, resource, uid):
    fields = (
        "domain_id",
        "revision",
        "content_key",
        "approval_status",
        "category",
        "label",
        "description",
        "change",
        "content_sha256",
        "approved_revision",
        "is_definition",
        "is_context",
    )
    data = {k: row[k] for k in fields if row.get(k) is not None}
    data.update(table_resource=table, domain_resource=resource, domain_uid=uid)
    value = row.get("value_json")
    if value is None:
        data["value_encoding"] = "no-value"
    else:
        raw = value.encode()
        data["value_sha256"] = hashlib.sha256(raw).hexdigest()
        data.update(value_encoding="json", value_data=value)
        if _size(data) > ASPECT_BUDGET:
            data.update(
                value_encoding="gzip-base64",
                value_data=base64.b64encode(gzip.compress(raw, mtime=0)).decode("ascii"),
            )
        if _size(data) > ASPECT_BUDGET:
            data.update(
                value_encoding="catalog-parts-v1",
                value_data=json.dumps(
                    {
                        "bytes": len(raw),
                        "part_bytes": PART_BYTES,
                        "parts": (len(raw) + PART_BYTES - 1) // PART_BYTES,
                    },
                    separators=(",", ":"),
                ),
            )
    if _size(data) > ASPECT_BUDGET:
        raise CatalogError("The editorial lookup metadata exceeds the Dataplex aspect size limit.")
    return data


def _entry_id(row):
    identity = json.dumps(
        [row["content_key"], row["approval_status"]], separators=(",", ":"), ensure_ascii=False
    )
    return "record-" + hashlib.sha256(identity.encode()).hexdigest()


def _part_id(record_id, index):
    return f"value-{record_id.removeprefix('record-')}-{index:07d}"


def _parts(row, header, record_id):
    raw = row["value_json"].encode()
    fields = (
        "domain_id",
        "domain_resource",
        "domain_uid",
        "revision",
        "content_key",
        "approval_status",
        "category",
        "content_sha256",
        "table_resource",
    )
    for index, start in enumerate(range(0, len(raw), PART_BYTES)):
        part = raw[start : start + PART_BYTES]
        data = {k: header[k] for k in fields if k in header}
        data.update(
            label=f"Value part {index + 1} · {header['label'][:280]}",
            value_encoding="base64-part-v1",
            value_data=base64.b64encode(part).decode("ascii"),
            value_sha256=hashlib.sha256(part).hexdigest(),
        )
        if _size(data) > ASPECT_BUDGET:
            raise CatalogError("The value part exceeds the native catalog aspect size limit.")
        yield _part_id(record_id, index), data


def _expected(scope, receipt, verified_rows, group):
    from .domain_google_editorial import SCHEMA

    if len(verified_rows) != receipt.get("counts", {}).get(TABLE):
        raise CatalogError("Editorial row count differs from the Google receipt.")
    if rows_digest(wire_row(SCHEMA, row) for row in verified_rows) != receipt.get("row_sha256", {}).get(
        TABLE
    ):
        raise CatalogError("The supplied editorial records differ from the verified Google snapshot.")
    resource = scope.canonical(receipt.get("binding")) or group["entry_group"]
    uid = receipt.get("uid") or group["entry_group_uid"]
    if receipt.get("scope_mode") == "entry_group":
        resource, uid = group["entry_group"], group["entry_group_uid"]
    expected = {}
    for row in verified_rows:
        if (
            row["domain_id"] != receipt["domain_id"]
            or row["revision"] != receipt["revision"]
            or row["approval_status"] not in {"approved", "pending"}
            or not row["content_key"]
        ):
            raise CatalogError("An editorial row belongs to another scope or has an unknown approval state.")
        entry_id = _entry_id(row)
        if entry_id in expected:
            raise CatalogError("Duplicate editorial key and approval state.")
        header = _aspect(row, scope.table, resource, uid)
        expected[entry_id] = header
        if header["value_encoding"] == "catalog-parts-v1":
            expected.update(_parts(row, header, entry_id))
    return expected


def _group_entries(scope):
    """Never follow links from data records; enumerate only the selected native group."""
    name = scope.group + "/entries"
    prefix = scope.canonical(name) + "/"
    entries, tokens, params = {}, set(), {"pageSize": 100}
    while True:
        page = _get(scope.session, name, params=params)
        for stub in page.get("entries", []):
            canonical = scope.canonical(stub.get("name", ""))
            suffix = canonical.removeprefix(prefix)
            # Dataplex creates a system entry describing the group itself.
            # Verify its exact identity and source before omitting it from the editorial rows.
            source = stub.get("entrySource", {})
            if (
                canonical == prefix + scope.group.rsplit("/", 1)[1] + "_entry"
                and stub.get("entryType")
                in {
                    "projects/655216118709/locations/global/entryTypes/entrygroup",
                    "projects/dataplex-types/locations/global/entryTypes/entrygroup",
                }
                and source.get("system") == "Dataplex"
                and source.get("platform") == "GCP"
                and scope.canonical(source.get("resource")) == scope.canonical(scope.group)
            ):
                continue
            if (
                not canonical.startswith(prefix)
                or not re.fullmatch(r"(?:record-[a-f0-9]{64}|value-[a-f0-9]{64}-[0-9]{7})", suffix)
                or suffix in entries
            ):
                raise CatalogError("A foreign or duplicated entry occurred in the native group.")
            entries[suffix] = stub
        token = page.get("nextPageToken")
        if not token:
            return entries
        if not isinstance(token, str) or token in tokens:
            raise CatalogError("Google returned inconsistent native entry pagination.")
        tokens.add(token)
        params["pageToken"] = token


def _body(scope, data):
    body = {
        "entryType": scope.entry_type,
        "entrySource": {
            "system": "Knowledge Catalog Curator",
            "displayName": data["label"][:500],
            "resource": scope.table,
            "labels": {
                "kc_domain": data["domain_id"],
                "approval_status": data["approval_status"],
                "kc_revision": str(data["revision"]),
            },
        },
        "aspects": {scope.aspect_key: {"data": data}},
    }
    if data["value_encoding"] == "base64-part-v1":
        body["parentEntry"] = scope.group + "/entries/" + _entry_id(data)
        body["entrySource"]["labels"]["kc_role"] = "value_part"
    return body


def _same_data(actual, expected):
    if actual == expected:
        return True
    # The gzip header and DEFLATE representation can differ across Python and zlib versions.
    if (
        not isinstance(actual, dict)
        or actual.get("value_encoding") != "gzip-base64"
        or expected.get("value_encoding") != "gzip-base64"
    ):
        return False
    if {k: v for k, v in actual.items() if k != "value_data"} != {
        k: v for k, v in expected.items() if k != "value_data"
    }:
        return False
    try:
        trusted = gzip.decompress(base64.b64decode(expected["value_data"], validate=True))
        decoder = zlib.decompressobj(zlib.MAX_WBITS | 16)
        raw = decoder.decompress(base64.b64decode(actual["value_data"], validate=True), len(trusted) + 1)
        return decoder.eof and not decoder.unused_data and raw == trusted
    except (KeyError, TypeError, ValueError, OSError, zlib.error):
        return False


def _check_entry(scope, name, data, entry):
    expected = _body(scope, data)
    if scope.canonical(entry.get("name")) != scope.canonical(name):
        raise CatalogError("Google returned an entry from a different group.")
    if not any("data" in a for a in entry.get("aspects", {}).values()):
        entry = _get(scope.session, name, params={"view": "FULL"})
    alternate = f"{scope.project}.{scope.location}.{KIND}"
    aspect = entry.get("aspects", {}).get(scope.aspect_key) or entry.get("aspects", {}).get(alternate) or {}
    source = entry.get("entrySource", {})
    if (
        scope.canonical(entry.get("name")) != scope.canonical(name)
        or scope.canonical(entry.get("entryType")) != scope.canonical(scope.entry_type)
        or scope.canonical(entry.get("parentEntry")) != scope.canonical(expected.get("parentEntry"))
        or any(source.get(k) != v for k, v in expected["entrySource"].items())
        or not _same_data(aspect.get("data"), data)
    ):
        raise CatalogError(f"Native entry {name} differs from the scoped editorial record.")
    return {"name": scope.canonical(name), **aspect["data"]}


def _logical_records(verified):
    records = []
    parts = {}
    for entry in verified:
        if entry["value_encoding"] == "base64-part-v1":
            parts[entry["name"].rsplit("/", 1)[1]] = entry
        else:
            records.append(entry)
    for header in records:
        if header["value_encoding"] != "catalog-parts-v1":
            continue
        manifest = json.loads(header["value_data"])
        record_id = header["name"].rsplit("/", 1)[1]
        raw = b"".join(
            base64.b64decode(parts.pop(_part_id(record_id, n))["value_data"], validate=True)
            for n in range(manifest["parts"])
        )
        if len(raw) != manifest["bytes"] or hashlib.sha256(raw).hexdigest() != header["value_sha256"]:
            raise CatalogError("The reassembled native catalog value differs from its recorded digest.")
        header["value_json"] = raw.decode("utf-8")
    if parts:
        raise CatalogError("The native catalog contains value parts without a verified editorial record.")
    return records


def _catalog_entries(session, receipt, *, create, approval_status=None, verified_rows=None):
    if approval_status not in {None, "pending", "approved"}:
        raise ValueError("Select the approved or pending editorial state.")
    scope = _scope_from_receipt(session, receipt)
    if verified_rows is None and create and receipt.get("completion_protocol"):
        verified_rows = _verified_rows(scope, receipt, staging_index=True)
    rows = _verified_rows(scope, receipt) if verified_rows is None else verified_rows
    group = scope.group_identity(create=create and receipt.get("scope_mode") != "entry_group")
    claimed = receipt if receipt.get("scope_mode") == "entry_group" else receipt.get("native_entries")
    if claimed and (
        scope.canonical(claimed.get("entry_group")) != group["entry_group"]
        or claimed.get("entry_group_uid") != group["entry_group_uid"]
    ):
        raise CatalogError("The native entry group no longer matches the receipt.")
    expected = _expected(scope, receipt, rows, group)
    _types(scope, create)
    present = _group_entries(scope)
    if present.keys() - expected.keys():
        raise CatalogError("The native catalog group contains records outside the confirmed snapshot.")
    collection = scope.group + "/entries"

    # Google only returns BASIC metadata in entries.list. Read complete aspects
    # concurrently within the already verified group to keep chat queries responsive.
    def read_entry(key):
        return _check_entry(scope, collection + "/" + key, expected[key], present[key])

    with ThreadPoolExecutor(max_workers=8) as executor:
        verified = list(executor.map(read_entry, present))
    # Record IDs sort before their child value IDs. Google's parentEntry must already exist.
    missing = sorted(expected.keys() - present.keys())
    if missing and not create:
        raise CatalogError("The native catalog index is incomplete for the requested revision.")
    for key in missing:
        step = {
            "method": "POST",
            "url": KC + "/" + collection + "?" + urlencode({"entryId": key}),
            "body": _body(scope, expected[key]),
        }
        try:
            created = google_request(scope.session, step)
        except GoogleHttpError as exc:
            if exc.status != 409:
                raise
            created = _get(scope.session, collection + "/" + key, params={"view": "FULL"})
        verified.append(_check_entry(scope, collection + "/" + key, expected[key], created))
    if create and _group_entries(scope).keys() != expected.keys():
        raise CatalogError("The saved native catalog index does not contain exactly the expected entries.")
    if scope.group_identity(create=False) != group:
        raise CatalogError("The entry group was replaced during verification.")
    records = _logical_records(verified)
    counts = Counter(row["approval_status"] for row in records)
    result = {
        "version": "v1",
        **group,
        "verified_count": len(records),
        "verified_counts": {state: counts[state] for state in ("approved", "pending")},
        "value_encodings": dict(Counter(row["value_encoding"] for row in records)),
        "table_resource": scope.table,
        "row_sha256": receipt["row_sha256"][TABLE],
    }
    if len(verified) != len(records):
        result["value_part_count"] = len(verified) - len(records)
    if not create:
        prior = receipt.get("native_entries")
        if prior is not None and prior != result:
            raise CatalogError("The verified native index differs from its publication receipt.")
        result["entries"] = sorted(
            (row for row in records if approval_status is None or row["approval_status"] == approval_status),
            key=lambda row: (row["content_key"], row["approval_status"]),
        )
    return result


def sync_native_entries(session, *, receipt):
    """Idempotently publish verified BigQuery editorial values in one native catalog group."""
    return _catalog_entries(session, receipt, create=True)


def read_native_entries(session, *, receipt, approval_status=None, verified_rows=None):
    """Verify all native entries and return only records in the requested state."""
    return _catalog_entries(
        session, receipt, create=False, approval_status=approval_status, verified_rows=verified_rows
    )
