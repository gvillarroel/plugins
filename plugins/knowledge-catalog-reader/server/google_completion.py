"""Verify the publisher's final create-only BigQuery table before exposing a v1 snapshot."""

import base64
import hashlib
import json
import re


TABLE = "publication_receipt_v1"
V1 = "kc-publication-v1"
FIELDS = "tableReference,type,numRows,schema(fields(name,type,mode)),description,labels,creationTime"
REQUIRED_TABLES = {"items", "documents", "editorial_content_v1", "editorial_history_v1"}


class CompletionError(ValueError):
    def __init__(self, reason):
        super().__init__("The Google publication completion receipt could not be verified (" + reason + ").")
        self.reason = reason


def completion_fields(labels):
    return {"completion_protocol": labels["kc_completion"]} if "kc_completion" in labels else {}


def merge_completion(first, second):
    protocols = {s["completion_protocol"] for s in (first, second) if "completion_protocol" in s}
    if len(protocols) > 1:
        return {"completion_protocol": "conflicting"}
    return {"completion_protocol": protocols.pop()} if protocols else {}


def _same_native(expected, actual, owners):
    if not isinstance(expected, str) or not isinstance(actual, str):
        return False
    left, right = expected.split("/", 2), actual.split("/", 2)
    return (len(left) == len(right) == 3 and left[0] == right[0] == "projects" and left[2] == right[2]
            and left[1] in owners and right[1] in owners)


def _matches_manifest(data, snap, owners):
    project = data.get("project")
    resource = f"//bigquery.googleapis.com/projects/{project}/datasets/{snap['dataset']}"
    if (data.get("protocol") != V1 or not isinstance(project, str) or project not in owners or data.get("domain_id") != snap["id"]
            or type(data.get("revision")) is not int or data["revision"] != snap["revision"]
            or any(data.get(key) != snap[key] for key in ("location", "snapshot", "dataset", "scope_mode"))
            or data.get("resource") != resource or data.get("ledger") != resource + "/tables/editorial_content_v1"
            or not isinstance(data.get("confirmation"), str) or not re.fullmatch("[a-f0-9]{64}", data["confirmation"])
            or not isinstance(data.get("dataset_created"), str) or not re.fullmatch(r"[0-9]{1,20}", data["dataset_created"])
            or (snap.get("dataset_created") and snap["dataset_created"] != data["dataset_created"])):
        return False
    counts, hashes = data.get("counts"), data.get("row_sha256")
    if (not isinstance(counts, dict) or not isinstance(hashes, dict) or counts.keys() != hashes.keys()
            or not REQUIRED_TABLES <= counts.keys() or TABLE in counts
            or any(not re.fullmatch("[a-z][a-z0-9_]{0,127}", k) or type(v) is not int or not 0 <= v <= 2**63-1
                   or not isinstance(hashes[k], str) or not re.fullmatch("[0-9a-f]{64}", hashes[k]) for k, v in counts.items())):
        return False
    if snap["scope_mode"] == "entry_group":
        resources, uids = ("entry_group",), ("entry_group_uid",)
    else:
        resources, uids = ("binding", "assignment"), ("uid", "assignment_uid")
    if not all(_same_native(snap[key], data.get(key), owners) for key in resources) or any(
            data.get(key) != snap[key] for key in uids):
        return False
    native = data.get("native_entries")
    if native is not None:
        if not isinstance(native, dict) or not isinstance(native.get("entry_group_uid"), str) or not native["entry_group_uid"]:
            return False
        from google_directory import group_id
        group = f"projects/{project}/locations/{snap['location']}/entryGroups/{group_id(snap['id'], snap['revision'])}"
        if not _same_native(group, native.get("entry_group"), owners):
            return False
        if snap.get("entry_group_uid") and snap["entry_group_uid"] != native["entry_group_uid"]:
            return False
    return True


async def _confirm_native_number(api, snap, manifest, owners):
    """Prove an optional numeric alias using the known native resource, even without projects.get."""
    index = manifest.get("native_entries")
    if snap.get("project_number") or snap["project"].isdigit() or not isinstance(index, dict):
        return None
    match = re.fullmatch(r"projects/([0-9]{6,30})/.+", str(index.get("entry_group", "")))
    if not match or not _matches_manifest(manifest, snap, owners | {match[1]}):
        return None
    formal = snap["scope_mode"] == "data_domain"
    resource = snap["binding" if formal else "entry_group"]
    uid = snap["uid" if formal else "entry_group_uid"]
    native = await api.get("https://dataplex.googleapis.com/v1/" + resource, params={"fields": "name,uid"})
    if native.get("name") != "projects/" + match[1] + "/" + resource.split("/", 2)[2] or native.get("uid") != uid:
        raise CompletionError("PROJECT_NUMBER_UNVERIFIED")
    return match[1]


async def verified_completion(api, snapshot):
    if "completion_protocol" not in snapshot:
        return snapshot
    if snapshot["completion_protocol"] != "v1":
        raise CompletionError("UNSUPPORTED_COMPLETION_PROTOCOL")
    project, dataset = snapshot["project"], snapshot["dataset"]
    owners = {project, snapshot.get("project_number")} - {None}
    path = f"projects/{project}/datasets/{dataset}/tables/{TABLE}"
    table = await api.get("https://bigquery.googleapis.com/bigquery/v2/" + path, params={"fields": FIELDS})
    ref = table.get("tableReference") or {}
    labels, schema, raw = table.get("labels"), table.get("schema"), table.get("description")
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if (not isinstance(ref, dict) or not isinstance(ref.get("projectId"), str) or ref["projectId"] not in owners
            or ref.get("datasetId") != dataset or ref.get("tableId") != TABLE
            or table.get("type") != "TABLE" or table.get("numRows") != "0"
            or not isinstance(fields, list) or len(fields) != 1 or not isinstance(fields[0], dict)
            or fields[0].get("name") != "publication" or fields[0].get("type") != "STRING"
            or fields[0].get("mode", "NULLABLE") != "NULLABLE" or not isinstance(labels, dict)
            or labels.get("kc_completion") != "v1" or labels.get("kc_snapshot") != snapshot["snapshot"]
            or labels.get("kc_domain") != snapshot["id"] or not isinstance(raw, str)):
        raise CompletionError("INVALID_COMPLETION_TABLE")
    digest = hashlib.sha256(raw.encode("utf-8"))
    if labels.get("kc_manifest") != base64.b32encode(digest.digest()).decode("ascii").rstrip("=").lower():
        raise CompletionError("COMPLETION_DIGEST_MISMATCH")
    try:
        manifest = json.loads(raw)
    except ValueError:
        raise CompletionError("INVALID_COMPLETION_MANIFEST") from None
    if not isinstance(manifest, dict) or json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":")) != raw:
        raise CompletionError("COMPLETION_SCOPE_MISMATCH")
    if not _matches_manifest(manifest, snapshot, owners):
        number = await _confirm_native_number(api, snapshot, manifest, owners)
        if not number:
            raise CompletionError("COMPLETION_SCOPE_MISMATCH")
        snapshot = {**snapshot, "project_number": number}
    if snapshot["scope_mode"] == "data_domain" and not manifest.get("native_entries"):
        snapshot = {k: v for k, v in snapshot.items() if k not in ("entry_group", "entry_group_uid")}
    return {**snapshot, "completion_receipt": {"table": "//bigquery.googleapis.com/" + path, "sha256": digest.hexdigest(),
                                              "confirmation": manifest["confirmation"], "tables": sorted(manifest["counts"])}}
