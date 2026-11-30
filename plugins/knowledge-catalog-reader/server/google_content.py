"""Read an editorial snapshot and its cited documents directly from Google."""

import asyncio
import base64
import hashlib
import json
import re
import zlib
from urllib.parse import urlsplit

from bigquery_target import TABLE
from reader import DOMAIN_ID, KINDS, PROJECT

DATAPLEX = "https://dataplex.googleapis.com/v1/"
ENTRY_TYPE = "kc-editorial-record-v1"
MAX_INT64 = 2**63 - 1
PART_BYTES = 64 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")
COLUMNS = ("domain_id", "revision", "content_key", "category", "approval_status", "change", "label",
           "description", "content_sha256", "approved_revision", "value_json", "is_definition", "is_context")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _parameters(values):
    return [{"name": name, "parameterType": {"type": "INT64" if type(value) is int else "STRING"},
             "parameterValue": {"value": str(value)}} for name, value in values.items()]


def _canonical(snapshot, name):
    if snapshot.get("project_number") and isinstance(name, str) and name.startswith(f"projects/{snapshot['project']}/"):
        return f"projects/{snapshot['project_number']}/" + name.split("/", 2)[2]
    return name


def _scope(snapshot):
    domain, revision = snapshot["id"], snapshot["revision"]
    project, number, region = snapshot["project"], snapshot.get("project_number"), snapshot["location"]
    fingerprint, dataset = snapshot["snapshot"], snapshot["dataset"]
    if (not DOMAIN_ID.fullmatch(domain) or not PROJECT.fullmatch(project)
            or (number is not None and (not isinstance(number, str) or not re.fullmatch(r"\d+", number)))
            or not re.fullmatch(r"[a-z][a-z0-9-]+", region) or type(revision) is not int
            or not 1 <= revision <= MAX_INT64 or not re.fullmatch(r"[a-f0-9]{24}", fingerprint)
            or dataset != f"kc_{domain.replace('-', '_')}_r{revision}_{fingerprint[:12]}"):
        raise ValueError("The dataset does not belong to the selected Google domain revision.")
    parent = f"projects/{number or project}/locations/{region}"
    group = _canonical(snapshot, snapshot.get("entry_group"))
    if group:
        suffix = _sha(f"{domain}/{revision}".encode())[:20]
        group_id = f"kc-{domain[:24].rstrip('-')}-r{revision}-{suffix}"
        if group != f"{parent}/entryGroups/{group_id}" or not snapshot.get("entry_group_uid"):
            raise ValueError("The native entry group does not belong to the selected Google domain revision.")
    mode = snapshot["scope_mode"]
    if mode == "entry_group" and group and not snapshot.get("binding"):
        identity = {key: snapshot[key] for key in ("entry_group", "entry_group_uid")}
    elif mode == "data_domain":
        binding = _canonical(snapshot, snapshot["binding"])
        if (not re.fullmatch(re.escape(parent) + r"/dataDomains/[a-zA-Z0-9_-]+", binding)
                or _canonical(snapshot, snapshot["assignment"]) != binding + "/bindings/dataset-" + fingerprint
                or not snapshot.get("uid") or not snapshot.get("assignment_uid")):
            raise ValueError("The Google data domain assignment does not match this snapshot.")
        identity = {key: snapshot[key] for key in ("binding", "uid", "assignment", "assignment_uid")}
    else:
        raise ValueError("The snapshot has no verified Google domain scope.")
    return {"domain_id": domain, "revision": revision, "project": project, "location": region,
            "scope_mode": mode, **identity, "dataset": f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}"}


def _bounds(limit, offset, maximum):
    if (type(limit) is not int or not 1 <= limit <= maximum or type(offset) is not int
            or not 0 <= offset <= MAX_INT64 - limit):
        raise ValueError(f"Use a nonnegative offset and a page size between 1 and {maximum} within INT64.")


def _editorial_value(row, scope):
    status, change, approved = row["approval_status"], row["change"], row["approved_revision"]
    if ((row["domain_id"], row["revision"]) != (scope["domain_id"], scope["revision"])
            or not isinstance(row["content_key"], str) or not row["content_key"]
            or status not in {"approved", "pending"} or row["version_count"] != 1):
        raise ValueError("An editorial row has a different scope or duplicate version.")
    if status == "approved":
        valid = change is None and type(approved) is int and 1 <= approved <= scope["revision"]
    else:
        valid = (approved is None and change in {"added", "modified", "deleted"}
                 and row["approved_versions"] == (0 if change == "added" else 1))
    if not valid:
        raise ValueError("The editorial change does not match the approved and proposed versions.")
    raw, digest = row["value_json"], row["content_sha256"]
    if change == "deleted":
        if raw is not None or digest is not None:
            raise ValueError("A pending deletion must have an empty value and digest.")
        return None
    if not DIGEST.fullmatch(digest or "") or (raw is None and status != "approved"):
        raise ValueError("The editorial record is missing its proposed value or content digest.")
    if raw is not None:
        parsed = json.loads(raw)
        if _sha(_json(parsed).encode()) != digest:
            raise ValueError("The editorial value differs from its recorded SHA-256.")
        return parsed
    return None


async def _native_data(api, snapshot, name, *, parent=None):
    entry = await api.get(DATAPLEX + name, params={"view": "FULL"})
    project = snapshot["project"]
    number, region = snapshot.get("project_number"), snapshot["location"]
    returned = entry.get("name", "")
    # The GET was sent to the caller's project ID. Google may canonicalize that exact
    # resource to a project number even when Resource Manager project metadata is private.
    if not number and name.startswith(f"projects/{project}/") and isinstance(returned, str):
        match = re.fullmatch(r"projects/([0-9]+)/" + re.escape(name.split("/", 2)[2]), returned)
        if match:
            number = match[1]
            snapshot = {**snapshot, "project_number": number}
    aspect_owners = {project, number} - {None}
    aspects = entry.get("aspects", {})
    aspect_keys = {f"{owner}.{region}.{ENTRY_TYPE}" for owner in aspect_owners}
    matching = [v.get("data") for k, v in aspects.items() if k in aspect_keys]
    if not number and (re.match(r"projects/[0-9]+/", entry.get("entryType") or "")
                       or (not matching and any(re.fullmatch(r"[0-9]+" + re.escape(f".{region}.{ENTRY_TYPE}"), k) for k in aspects))):
        raise ValueError(f"Google returned a numeric entry type without confirming the project number of {project}. "
                         "The resourcemanager.projects.get permission can verify this native index.")
    expected_type = f"projects/{number or project}/locations/{region}/entryTypes/{ENTRY_TYPE}"
    if (_canonical(snapshot, returned) != _canonical(snapshot, name)
            or _canonical(snapshot, entry.get("entryType")) != expected_type
            or _canonical(snapshot, entry.get("parentEntry")) != _canonical(snapshot, parent)):
        raise ValueError("Google returned a native catalog entry outside the selected index.")
    if len(matching) != 1 or not isinstance(matching[0], dict):
        raise ValueError("The native catalog entry lacks its scoped editorial aspect.")
    return snapshot, entry.get("entrySource", {}), matching[0]


async def _verify_native(api, snapshot, scope, row):
    group = _canonical(snapshot, snapshot["entry_group"])
    entry_id = _sha(_json([row["content_key"], row["approval_status"]]).encode())
    name = f"{group}/entries/record-{entry_id}"
    snapshot, source, aspect = await _native_data(api, snapshot, name)
    table = scope["dataset"] + "/tables/" + TABLE
    labels = {"kc_domain": scope["domain_id"], "kc_revision": str(scope["revision"]),
              "approval_status": row["approval_status"]}
    logical_scope = _canonical(snapshot, scope.get("binding") or group)
    if not snapshot.get("project_number") and re.match(r"projects/[0-9]+/", aspect.get("domain_resource") or ""):
        raise ValueError(f"Google did not confirm the numeric catalog owner of {scope['project']}. "
                         "The resourcemanager.projects.get permission can verify this native index.")
    native_fields = {key: row[key] for key in COLUMNS if key != "value_json"}
    native_fields.update(table_resource=table, domain_resource=logical_scope,
                         domain_uid=scope.get("uid") or snapshot["entry_group_uid"])
    if (source.get("system") != "Knowledge Catalog Curator" or source.get("resource") != table
            or source.get("labels") != labels or source.get("displayName") != row["label"][:500]
            or any(aspect.get(k) != v for k, v in native_fields.items())):
        raise ValueError("The native catalog aspect and BigQuery editorial record have different identities or metadata.")
    raw = row["value_json"]
    encoding, payload = aspect.get("value_encoding"), aspect.get("value_data")
    if raw is None:
        if encoding != "no-value" or payload is not None or aspect.get("value_sha256") is not None:
            raise ValueError("The native catalog entry supplies a different editorial value.")
        return name
    raw_bytes = raw.encode()
    if aspect.get("value_sha256") != _sha(raw_bytes):
        raise ValueError("The native catalog value digest differs from BigQuery.")
    if encoding == "json" and payload == raw:
        return name
    if encoding == "gzip-base64":
        decoder = zlib.decompressobj(zlib.MAX_WBITS | 16)
        try:
            expanded = decoder.decompress(base64.b64decode(payload, validate=True), len(raw_bytes) + 1)
        except (TypeError, ValueError, zlib.error) as exc:
            raise ValueError("The compressed native catalog value is invalid.") from exc
        if decoder.eof and not decoder.unused_data and expanded == raw_bytes:
            return name
    if encoding == "catalog-parts-v1":
        count = (len(raw_bytes) + PART_BYTES - 1) // PART_BYTES
        if json.loads(payload) != {"bytes": len(raw_bytes), "parts": count, "part_bytes": PART_BYTES}:
            raise ValueError("The native catalog value part manifest differs from BigQuery.")
        for index in range(count):
            child = f"{group}/entries/value-{entry_id}-{index:07d}"
            _, child_source, part = await _native_data(api, snapshot, child, parent=name)
            expected = raw_bytes[index * PART_BYTES:(index + 1) * PART_BYTES]
            keys = ("domain_id", "revision", "domain_resource", "domain_uid", "content_key", "approval_status",
                    "category", "content_sha256", "table_resource")
            if (child_source.get("resource") != table or child_source.get("labels") != {**labels, "kc_role": "value_part"}
                    or any(part.get(k) != aspect.get(k) for k in keys)
                    or part.get("value_encoding") != "base64-part-v1" or part.get("value_sha256") != _sha(expected)
                    or part.get("value_data") != base64.b64encode(expected).decode("ascii")):
                raise ValueError("The native catalog value part differs from BigQuery.")
        return name
    raise ValueError("The native catalog value differs from BigQuery.")


async def read_content(api, snapshot, *, status="approved", kind=None, content_key=None, change="all",
                       include_values=True, limit=25, offset=0):
    """Read one page and verify the native equivalent of each returned indexed row."""
    scope = _scope(snapshot)
    _bounds(limit, offset, 100)
    kind = "all" if kind is None else kind
    if (status not in {"approved", "pending", "all"} or kind not in KINDS
            or change not in {"added", "modified", "deleted", "all"} or type(include_values) is not bool
            or (content_key is not None and not isinstance(content_key, str))):
        raise ValueError("Unknown editorial status, category, change or content key filter.")
    values = {"domain_id": scope["domain_id"], "revision": scope["revision"]}
    scoped = ["domain_id = @domain_id", "revision = @revision"]
    if content_key is not None:
        scoped.append("content_key = @content_key")
        values["content_key"] = content_key
    conditions = []
    if kind == "definition":
        conditions.append("is_definition")
    elif kind != "all":
        conditions.append("category = @kind")
        values["kind"] = kind
    if status != "all":
        conditions.append("approval_status = @status")
        values["status"] = status
    if change != "all":
        conditions.append("change = @change")
        values["change"] = change
    table = f"{scope['project']}.{snapshot['dataset']}.{TABLE}"
    # Keep approval-pair checks independent of the requested status and paginate one consistent query.
    sql = f"""
        WITH versions AS (
          SELECT {', '.join(COLUMNS)},
                 COUNT(*) OVER (PARTITION BY content_key, approval_status) AS version_count,
                 COUNTIF(approval_status = 'approved') OVER (PARTITION BY content_key) AS approved_versions
          FROM `{table}` WHERE {' AND '.join(scoped)}
        ), matches AS (
          SELECT * FROM versions WHERE {' AND '.join(conditions) or 'TRUE'}
        ), page AS (
          SELECT * FROM matches ORDER BY content_key, approval_status LIMIT @page_size OFFSET @page_start
        )
        SELECT totals.total, page.* FROM (SELECT COUNT(*) AS total FROM matches) AS totals
        LEFT JOIN page ON TRUE ORDER BY page.content_key, page.approval_status"""
    values.update(page_size=limit, page_start=offset)
    result = await api.query(scope["project"], scope["location"], sql, _parameters(values))
    if not result or type(result[0].get("total")) is not int or result[0]["total"] < 0:
        raise ValueError("BigQuery returned an invalid editorial count.")
    total = result[0]["total"]
    source_rows = result
    if total <= offset and len(result) == 1 and all(result[0].get(key) is None for key in COLUMNS):
        source_rows = []
    if (any(row["total"] != total for row in result) or len(source_rows) != min(limit, max(0, total - offset))):
        raise ValueError("BigQuery returned an incomplete editorial page.")
    records = []
    previous = None
    for row in source_rows:
        value = _editorial_value(row, scope)
        pair = row["content_key"], row["approval_status"]
        if ((previous is not None and pair <= previous) or (content_key is not None and pair[0] != content_key)
                or (status != "all" and pair[1] != status) or (change != "all" and row["change"] != change)
                or (kind == "definition" and not row["is_definition"])
                or (kind not in {"all", "definition", row["category"]})):
            raise ValueError("BigQuery returned a record outside the selected editorial filter or order.")
        previous = pair
        entry = {key: row[key] for key in COLUMNS if key != "value_json"}
        if include_values:
            entry["value"] = value
        records.append(entry)
    if snapshot.get("entry_group"):
        # Batch native GETs to bound concurrent requests without claiming validation of unrequested rows.
        for index in range(0, len(records), 8):
            names = await asyncio.gather(*(_verify_native(api, snapshot, scope, row) for row in source_rows[index:index + 8]))
            for record, name in zip(records[index:], names):
                record["catalog_entry"] = name
        scope["catalog_index"] = {"entry_group": _canonical(snapshot, snapshot["entry_group"]),
                                  "entry_group_uid": snapshot["entry_group_uid"], "verified_page_records": len(records)}
    return {**scope, "origin": "verified_bigquery_table", "table": TABLE, "rows": records,
            "total": total, "offset": offset, "limit": limit, "next_offset": offset + limit if offset + limit < total else None}


async def read_document(api, snapshot, *, source_id, sha256, limit=4000, offset=0):
    """Verify the published text digest on Google and return Unicode slices at the original passage offsets."""
    scope = _scope(snapshot)
    _bounds(limit, offset, 16000)
    if not isinstance(source_id, str) or not source_id or not isinstance(sha256, str) or not DIGEST.fullmatch(sha256):
        raise ValueError("Choose a source and its full SHA-256 document version.")
    table = f"{scope['project']}.{snapshot['dataset']}.documents"
    # Compute the digest from all ordered passages. Only the requested excerpt crosses the API boundary.
    sql = rf"""
        WITH candidate AS (
          SELECT domain_id, revision, source_id, sha256, title, url, language, fetched_at, d.current AS is_current, passages,
                 (SELECT STRING_AGG(p.text, '\n\n' ORDER BY pos)
                  FROM UNNEST(passages) AS p WITH OFFSET AS pos) AS document_text,
                 ARRAY_LENGTH(passages) AS passage_count,
                 (SELECT COUNT(DISTINCT p.locator) FROM UNNEST(passages) AS p
                  WHERE LENGTH(p.locator) > 0 AND LENGTH(p.text) > 0) AS valid_locators
          FROM `{table}` AS d
          WHERE domain_id = @domain_id AND revision = @revision AND source_id = @source_id AND sha256 = @sha256
        )
        SELECT domain_id, revision, source_id, sha256, title, url, language, fetched_at, is_current,
               COUNT(*) OVER () AS version_count, passage_count, valid_locators,
               LOWER(TO_HEX(SHA256(document_text))) AS actual_sha256,
               CHAR_LENGTH(document_text) AS text_length,
               TO_JSON_STRING(ARRAY(
                 SELECT AS STRUCT locator, GREATEST(start_pos, @page_start) AS offset,
                        SUBSTR(text, GREATEST(0, @page_start - start_pos) + 1,
                               LEAST(start_pos + CHAR_LENGTH(text), @page_end) - GREATEST(start_pos, @page_start)) AS text
                 FROM (
                   SELECT p.locator, p.text, COALESCE(SUM(CHAR_LENGTH(p.text) + 2) OVER (
                       ORDER BY pos ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS start_pos
                   FROM UNNEST(passages) AS p WITH OFFSET AS pos
                 )
                 WHERE start_pos < @page_end AND start_pos + CHAR_LENGTH(text) > @page_start ORDER BY start_pos
               )) AS excerpts
        FROM candidate LIMIT 2"""
    values = {"domain_id": scope["domain_id"], "revision": scope["revision"], "source_id": source_id,
              "sha256": sha256, "page_start": offset, "page_end": offset + limit}
    rows = await api.query(scope["project"], scope["location"], sql, _parameters(values))
    if not rows:
        raise RuntimeError("The specified domain does not contain that document version.")
    doc = rows[0]
    if (len(rows) != 1 or doc["version_count"] != 1 or doc["domain_id"] != scope["domain_id"]
            or doc["revision"] != scope["revision"] or doc["source_id"] != source_id or doc["sha256"] != sha256
            or doc["actual_sha256"] != sha256 or type(doc["text_length"]) is not int or doc["text_length"] <= 0
            or doc["passage_count"] < 1 or doc["valid_locators"] != doc["passage_count"]):
        raise ValueError("The Google document scope, passage identity or SHA-256 differs from the pinned version.")
    url = urlsplit(doc["url"])
    if url.scheme != "https" or not url.hostname:
        raise ValueError("The Google document does not identify a captured HTTPS source.")
    excerpts = json.loads(doc["excerpts"])
    end = min(offset + limit, doc["text_length"])
    cursor = offset
    if not isinstance(excerpts, list):
        raise ValueError("BigQuery returned an invalid document page.")
    for part in excerpts:
        start, text = part["offset"], part["text"]
        if (type(start) is not int or start < cursor or not isinstance(text, str) or not text
                or start + len(text) > end or not isinstance(part["locator"], str) or not part["locator"]):
            raise ValueError("BigQuery returned an invalid document passage range.")
        cursor = start + len(text)
    header = {key: doc[key] for key in ("source_id", "sha256", "title", "url", "language", "fetched_at",
                                       "text_length", "passage_count")}
    header["current"] = doc["is_current"]
    return {"domain_id": scope["domain_id"], "domain_revision": scope["revision"], "origin": "google_snapshot",
            "document_table": scope["dataset"] + "/tables/documents", "document": header, "passages": excerpts,
            "next_offset": end if end < doc["text_length"] else None}
