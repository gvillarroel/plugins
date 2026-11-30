"""Select one version of an editorial record for content and evidence reads."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re

from reader import GOOGLE, LOCAL, _checked_identity, _checked_page, _directory, _google_targets
from reader import _resolve, _source_pins, _workspace_items


@dataclass
class SelectedRecord:
    identity: dict
    call: object = None
    row: dict | None = None
    citation_revision: int | None = None
    direct: bool = False
    storage: dict | None = None

    async def references(self):
        if self.row.get("change") == "deleted":
            return []
        domain = self.identity["domain"]
        items = {}
        if self.identity["origin"] == "editorial_workspace":
            items = await _workspace_items(self.call, domain, {"rows": [self.row]})
        return _source_pins({**self.row, "domain_id": domain["id"]}, self.citation_revision,
                            items.get(self.identity["content_key"]), quote_limit=None, direct=self.direct)


async def select_record(call, reference, content_key, revision, status, origin, project=None, expected_publication=None):
    if (not isinstance(content_key, str) or len(content_key) > 1024
            or not re.fullmatch(r"(?:domain|record|topic)(?:/[A-Za-z0-9_%-][A-Za-z0-9_.%-]*)+", content_key)):
        raise ValueError("Use the exact content_key returned by the catalog reader.")
    if type(revision) is not int or revision < 1:
        raise ValueError("Choose a positive record revision.")
    if status not in ("approved", "pending") or origin not in ("google", "workspace"):
        raise ValueError("Specify the record's approved or pending state and its google or workspace origin.")
    directory = await _directory(call, project, reference, revision=revision, origin=origin,
                                 expected_publication=expected_publication)
    matches = _resolve(reference, directory.domains)
    if len(matches) != 1:
        return SelectedRecord(directory.unresolved(matches))
    domain = matches[0]
    if selection := directory.selection_result(domain):
        return SelectedRecord(selection)

    cloud = origin == "google"
    if not cloud and domain["revision"] != revision:
        raise ValueError("The workspace revision has changed. Reopen the record at its current revision.")
    direct = directory.publications is not None
    call = directory.reader(call, domain, revision)
    identity = {"domain": domain, "content_key": content_key, "approval_status": status, "revision": revision,
                "origin": "google_snapshot" if cloud else "editorial_workspace"}
    args = {"domain_id": domain["id"], "expected_revision": revision, "status": status, "kind": "all",
            "limit": 1 if cloud else 100, "offset": 0}
    if cloud:
        args.update(content_key=content_key, include_values=True)
    while True:
        page = await call(GOOGLE if cloud else LOCAL, args)
        _checked_page(page, args)
        storage = None
        if cloud:
            targets = _google_targets(page, domain, args)
            query = targets["bigquery"]
            storage = {"catalog": targets["catalog"], "table": query["resource"],
                       "query": {k: query[k] for k in ("sql", "query_parameters", "query_endpoint", "location")}}
            if page["total"] > 1:
                raise ValueError("The Google content key and approval state did not identify one row.")
        for row in page["rows"]:
            _, _, key = _checked_identity(row, cloud, args, revision)
            if key == content_key:
                document_revision = page["local_revision"] if cloud and not direct else revision
                return SelectedRecord({**identity, "state": "ready"}, call, row, document_revision, direct, storage)
            if cloud:
                raise ValueError("Google returned a different record than the requested content key.")
        args["offset"] += args["limit"]
        if args["offset"] >= page["total"]:
            return SelectedRecord({**identity, "state": "record_not_found"})


def _pointer_tokens(path):
    if path is None:
        return None
    if not isinstance(path, str) or path and (not path.startswith("/") or re.search(r"~(?![01])", path)):
        raise ValueError("Use a JSON Pointer beginning with /, or an empty string for the complete value. Escape ~ as ~0 and / as ~1.")
    return [token.replace("~1", "/").replace("~0", "~") for token in path.split("/")[1:]]


def _at_pointer(value, tokens):
    for token in tokens:
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif (isinstance(value, list) and len(token) <= len(str(len(value)))
              and re.fullmatch(r"0|[1-9][0-9]*", token) and int(token) < len(value)):
            value = value[int(token)]
        else:
            return "not_found", None
    return "resolved", value


async def read_catalog_value(call, reference, content_key, revision, status, origin="google", project=None, value_path=None,
                             expected_publication=None):
    if origin != "google":
        raise ValueError("The complete published record is available with origin='google'.")
    tokens = _pointer_tokens(value_path)
    selected = await select_record(call, reference, content_key, revision, status, origin, project, expected_publication)
    if selected.row is None:
        return selected.identity
    row = selected.row
    value, digest = row.get("value"), row.get("content_sha256")
    if row.get("change") == "deleted":
        if value is not None or digest is not None:
            raise ValueError("The proposed deletion contains an unexpected editorial value.")
        value_state = "deleted"
    elif value is None and status == "approved" and re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        value_state = "digest_only"
    else:
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if value is None or sha256(encoded).hexdigest() != digest:
            raise ValueError("The returned editorial value differs from the recorded SHA-256.")
        if content_key.startswith("record/"):
            # Check ownership inside a stored record as well as on the Google table row.
            item = value[0] if isinstance(value, list) and value else None
            if (not isinstance(item, dict) or item.get("domain_id") != row["domain_id"]
                    or content_key != f"record/{item.get('kind')}/{item.get('id')}"):
                raise ValueError("The editorial value belongs to a different record.")
        value_state = "available"
    selection = {}
    if tokens is not None:
        path_state, value = _at_pointer(value, tokens) if value_state == "available" else ("unavailable", None)
        selection = {"value_path": value_path, "value_path_state": path_state}
    return {**selected.identity, **{k: row[k] for k in ("label", "category", "description", "change",
                "approved_revision", "content_sha256", "is_definition", "is_context", "catalog_entry") if k in row},
            "storage": selected.storage, "value_state": value_state, "value": value, **selection}
