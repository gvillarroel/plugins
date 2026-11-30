"""Execute only a freshly reconstructed and explicitly confirmed Google publication."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from requests.exceptions import RequestException

from . import domain_create, domain_home, domain_provider
from .domain_google_export import KC, google_package
from .domains import _log, _revision, _string
from .gcp import CatalogError


class GoogleHttpError(CatalogError):
    def __init__(self, status, method, url):
        self.status = status
        super().__init__(f"Google returned HTTP {status} for {method} {url.split('?')[0]}.")


def google_request(session, step, *, missing=False, content=None):
    method, url = step["method"], step["url"]
    kwargs = {}
    if content is not None:
        kwargs = {"data": content, "headers": {"Content-Type": step["contentType"]}}
    elif "body" in step:
        kwargs = {"json": step["body"]}
    try:
        response = session.request(method, url, timeout=30, allow_redirects=False, **kwargs)
    except RequestException:
        raise CatalogError("The connection was interrupted. Retry with the same confirmation.") from None
    if missing and response.status_code == 404:
        return None
    if not 200 <= response.status_code < 300:
        raise GoogleHttpError(response.status_code, method, url)
    try:
        result = response.json()
    except ValueError:
        raise CatalogError("Google returned an unreadable response.") from None
    if not isinstance(result, dict):
        raise CatalogError("Google returned an unexpected result.")
    return result


def google_rows(get, url, count):
    params = {"maxResults": 1000, "formatOptions.useInt64Timestamp": "true"}
    seen, returned = set(), 0
    while True:
        page = get(url + "/data?" + urlencode(params))
        if str(page.get("totalRows")) != str(count):
            raise CatalogError("BigQuery reported a different row count.")
        for row in page.get("rows", []):
            returned += 1
            if returned > count:
                raise CatalogError("BigQuery returned more rows than it reported.")
            yield row
        token = page.get("pageToken")
        if not token:
            break
        if not isinstance(token, str) or token in seen:
            raise CatalogError("BigQuery returned inconsistent pagination.")
        seen.add(token)
        params["pageToken"] = token
    if returned != count:
        raise CatalogError("The paginated BigQuery read ended before all rows arrived.")


def rows_digest(rows):
    hashes = sorted(hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest() for row in rows)
    return hashlib.sha256(b"".join(hashes)).hexdigest()


def _owner_digest(confirmation, owner):
    return hashlib.sha256((confirmation + "\n" + (owner or "")).encode()).hexdigest()


class GoogleImport:
    def __init__(self, store, plan, files, project, location, session):
        self.store, self.plan, self.files = store, plan, files
        self.project, self.location, self.session = project, location, session
        self.domain = plan["sourceDomain"]
        self.binding = plan["targetDomain"]["check"]["url"].removeprefix(KC + "/")
        self.dataset = plan["dedicatedDataset"]["create"]["body"]["datasetReference"]["datasetId"]

    def current(self, conn):
        current = self.store._summary(conn, self.domain["id"])
        _revision(current, self.domain["revision"])
        domain_home.resolve(current, self.project, self.location)
        if not domain_create.can_create(self.store.path.parent, self.project, self.location):
            raise ValueError("Writes are disabled for this project and location.")

    def completion_owner(self, conn, result):
        """Recheck local ownership after Google verified the immutable revision."""
        current = self.store._summary(conn, self.domain["id"])
        if ((current["project"], current["location"]) != (self.project, self.location)
                or current["revision"] < self.domain["revision"]):
            raise CatalogError("The domain home or its revision history changed during publication.")
        original_identity = self.domain["binding"], self.domain["google_uid"]
        current_identity = current["binding"], current["google_uid"]
        confirmed_identity = result.get("binding"), result.get("uid")
        if current_identity != original_identity and current_identity != confirmed_identity:
            raise CatalogError("The Google identity changed during publication.")
        if (result["scope_mode"] == "data_domain" and not current["binding"] and
                (current["parent_id"], current["parent_binding"]) !=
                (self.domain["parent_id"], self.domain["parent_binding"])):
            raise CatalogError("The parent domain changed while its Google binding was being created.")
        return current

    def save_completion(self, conn, result):
        if result["scope_mode"] == "data_domain":
            owner = None
            if self.plan["gates"]["ownerContactProvided"]:
                owner = self.plan["targetDomain"]["createIfMissing"]["body"]["contacts"]["identities"][0]["contactName"]
            result["owner_option_sha256"] = _owner_digest(result["confirmation"], owner)
        key = (self.domain["id"], self.binding, "complete/" + result["confirmation"])
        conn.execute("INSERT OR IGNORE INTO google_import_receipts VALUES (?,?,?,?)", (*key, json.dumps(result)))
        saved = conn.execute(
            "SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?", key
        ).fetchone()
        if {**json.loads(saved[0]), "mode": "published"} != result:
            raise CatalogError("Concurrent publication returned a different Google resource identity.")

    def request(self, method, url, **kwargs):
        """Guard every Google mutation, including writes issued by the native index helper."""
        if method != "GET":
            with self.store._transaction() as conn:
                self.current(conn)
        return self.session.request(method, url, **kwargs)

    def call(self, step, *, missing=False, content=None):
        return google_request(self, step, missing=missing, content=content)

    def get(self, url, *, missing=False):
        return self.call({"method": "GET", "url": url}, missing=missing)

    def receipt(self, step, value=None):
        with self.store._transaction(write=value is not None) as conn:
            key = (self.domain["id"], self.binding, step)
            if value is not None:
                conn.execute("INSERT OR IGNORE INTO google_import_receipts VALUES (?,?,?,?)", (*key, value))
            row = conn.execute(
                "SELECT value FROM google_import_receipts WHERE domain_id=? AND binding=? AND step=?", key
            ).fetchone()
            if value is not None and row[0] != value:
                raise CatalogError("A different receipt exists for this resource. Check its identity.")
            return row[0] if row else None

    def canonical(self, name):
        if not isinstance(name, str):
            return None
        prefix = f"projects/{self.project}/"
        return "projects/" + self.number + "/" + name[len(prefix) :] if name.startswith(prefix) else name

    def operation(self, step, *, key=None, expected=None):
        saved = self.receipt(key) if key else None
        raw = self.get(KC + "/" + saved) if saved else self.call(step)
        name = raw.get("name")
        if (
            name == ""
            and key is None
            and expected is None
            and step["url"].endswith("&validateOnly=true")
            and raw.get("done") is True
            and "error" not in raw
            and isinstance(raw.get("response", {}), dict)
        ):
            return raw.get("response", {})
        scope = f"projects/{self.number}/locations/{self.location}/operations/"
        if not re.fullmatch(re.escape(scope) + r"[\w-]{1,256}", self.canonical(name) or ""):
            raise CatalogError("The operation belongs to a different project or location.")
        if saved and saved != name:
            raise CatalogError("Google returned a different operation.")
        if key:
            self.receipt(key, name)
        deadline = time.monotonic() + 60
        while True:
            if raw.get("name") != name:
                raise CatalogError("The operation identity changed.")
            target = raw.get("metadata", {}).get("target")
            if target and expected and self.canonical(target) != self.canonical(expected):
                raise CatalogError("The operation belongs to a different resource.")
            if raw.get("done") is True:
                if "error" in raw:
                    if key:
                        with self.store._transaction(write=True) as conn:
                            conn.execute(
                                "DELETE FROM google_import_receipts WHERE domain_id=? AND binding=? "
                                "AND step=? AND value=?",
                                (self.domain["id"], self.binding, key, name),
                            )
                    raise CatalogError(
                        f"Google rejected operation {name}. Check its requirements and retry."
                    )
                response = raw.get("response")
                if not isinstance(response, dict) or (
                    expected and self.canonical(response.get("name")) != self.canonical(expected)
                ):
                    raise CatalogError("The operation did not confirm the requested resource.")
                return response
            if time.monotonic() >= deadline:
                raise CatalogError(f"Operation {name} is still pending in Google.")
            time.sleep(0.5)
            raw = self.get(KC + "/" + name)

    def parent(self):
        parent = self.plan["targetDomain"]["createIfMissing"]["body"].get("parentDataDomain", "")
        self.parent_uid = None
        if parent:
            expected = None
            if self.domain["parent_id"]:
                local = self.store.open_domain(self.domain["parent_id"])["domain"]
                if not local["google_uid"] or self.canonical(local["binding"]) != self.canonical(parent):
                    raise CatalogError("Publish and verify the parent domain at the destination first.")
                expected = local["google_uid"]
            elif not self.domain["google_uid"] or self.domain["parent_binding"] != parent:
                raise CatalogError("Verify the parent domain before importing its subdomain.")
            actual = self.get(KC + "/" + parent)
            self.parent_uid = required(actual, "uid")
            if (expected and self.parent_uid != expected) or self.canonical(
                actual.get("name")
            ) != self.canonical(parent):
                raise CatalogError("The parent domain identity changed.")
        return parent

    def ensure_domain(self, parent):
        target = self.plan["targetDomain"]
        expected_uid = self.domain["google_uid"] or self.receipt("uid")
        if self.receipt("create-domain") and not expected_uid:
            created = self.operation(target["createIfMissing"], key="create-domain", expected=self.binding)
            expected_uid = self.receipt("uid", required(created, "uid"))
        try:
            actual = self.call(target["check"], missing=True)
        except GoogleHttpError as error:
            if error.status != 403 or expected_uid or not self.plan["gates"]["ownerContactProvided"]:
                raise
            # This explicitly confirmed request can only create a new ID. A 409 never adopts its occupant.
            self.operation(target["validateCreateOnly"])
            actual = None
        if actual is None and not expected_uid:
            if not self.plan["gates"]["ownerContactProvided"]:
                raise ValueError("Specify the actual owner with --owner-name before creating the domain.")
            created = self.operation(target["createIfMissing"], key="create-domain", expected=self.binding)
            expected_uid = self.receipt("uid", required(created, "uid"))
            actual = self.call(target["check"])
        if not expected_uid or not actual or actual.get("uid") != expected_uid:
            raise CatalogError("The Google UID does not match a verified binding or creation receipt for this domain.")
        if self.canonical(actual.get("name")) != self.canonical(self.binding) or self.canonical(
            actual.get("parentDataDomain", "")
        ) != self.canonical(parent):
            raise CatalogError("Google returned a different domain identity or hierarchy.")
        return actual

    def ensure_dataset(self):
        step = self.plan["dedicatedDataset"]
        key = "dataset/" + self.dataset
        saved = self.receipt(key)
        data = self.call(step["preflight"], missing=True)
        if data is None and not saved:
            created = self.call(step["create"])
            saved = self.receipt(key, required(created, "creationTime"))
            data = self.call(step["preflight"])
        body = step["create"]["body"]
        if (
            not saved
            or not data
            or data.get("creationTime") != saved
            or data.get("datasetReference") != body["datasetReference"]
            or data.get("location", "").lower() != self.location.lower()
            or any(data.get("labels", {}).get(k) != v for k, v in body["labels"].items())
        ):
            raise CatalogError("The dataset does not match its creation receipt. Check its identity.")

    def table(self, name, step):
        if "load" in step:
            definition = json.loads(self.files[name + ".job.json"])
            job = self.call(step["poll"], missing=True)
            if job is None:
                self.call(step["load"], content=self.files[step["load"]["bodyFile"]])
                job = self.call(step["poll"])
            deadline = time.monotonic() + 60
            expected = definition["configuration"]["load"]
            while True:
                settings = job.get("configuration", {}).get("load", {})
                if (
                    job.get("jobReference") != definition["jobReference"]
                    or any(settings.get(k) != v for k, v in expected.items() if k != "maxBadRecords")
                    or settings.get("maxBadRecords", 0) != 0
                ):
                    raise CatalogError("The BigQuery job does not match the confirmed load.")
                status = job.get("status", {})
                if status.get("state") == "DONE":
                    if "errorResult" in status:
                        raise CatalogError("BigQuery rejected the load. Look up the jobId from the plan.")
                    break
                if time.monotonic() >= deadline:
                    raise CatalogError("The load is still pending. Retry with the same confirmation.")
                time.sleep(0.5)
                job = self.call(step["poll"])
        elif self.call(step["verify"], missing=True) is None:
            self.call(step["create"])
        table = self.call(step["verify"])
        reference = {"projectId": self.project, "datasetId": self.dataset, "tableId": name}
        fields = json.loads(self.files[name + ".schema.json"])
        if (
            table.get("tableReference") != reference
            or table.get("type") != "TABLE"
            or table.get("schema", {}).get("fields") != fields
            or str(table.get("numRows")) != str(step["rows"])
        ):
            raise CatalogError("BigQuery did not confirm the expected table, schema and row count.")
        self.verify_rows(name, step, fields)
        return "https://console.cloud.google.com/bigquery?" + urlencode(
            {"project": self.project, "p": self.project, "d": self.dataset, "t": name, "page": "table"}
        )

    def verify_rows(self, name, step, fields):
        expected = Counter(
            json.dumps(wire_row(fields, json.loads(line)), sort_keys=True)
            for line in self.files[name + ".ndjson"].splitlines()
        )
        for row in google_rows(self.get, step["verify"]["url"], step["rows"]):
            key = json.dumps(row, sort_keys=True)
            if expected[key] <= 0:
                raise CatalogError("The BigQuery content differs from the confirmed revision.")
            expected[key] -= 1
        if any(expected.values()):
            raise CatalogError("BigQuery is missing rows from the confirmed revision.")

    def assignment(self):
        step = self.plan["dataDomainBinding"]
        name = step["verify"]["url"].removeprefix(KC + "/")
        key = "assignment/" + self.dataset
        uid = self.receipt(key)
        try:
            data = self.call(step["verify"], missing=True)
        except GoogleHttpError as error:
            if error.status != 403 or uid:
                raise
            # Validation and create target only the already verified DataDomain and dataset.
            data = None
        if not uid and (data is None or self.receipt(key + "/operation")):
            if not self.receipt(key + "/operation"):
                self.operation(step["validate"])
            created = self.operation(step["create"], key=key + "/operation", expected=name)
            uid = self.receipt(key, required(created, "uid"))
            data = self.call(step["verify"])
        if (
            not uid
            or not data
            or data.get("uid") != uid
            or self.canonical(data.get("name")) != self.canonical(name)
            or data.get("resource") != step["resource"]
        ):
            raise CatalogError("The Google binding does not match the confirmed dataset and UID.")
        return data

    def finish(self, remote, assignment, urls):
        result = {
            "mode": "published",
            "domain_id": self.domain["id"],
            "revision": self.domain["revision"],
            "confirmation": self.plan["confirmation"],
            "scope_mode": "data_domain",
            "project": self.project,
            "location": self.location,
            "binding": self.binding,
            "uid": remote["uid"],
            "parent_uid": self.parent_uid,
            "assignment": assignment["name"],
            "assignment_uid": assignment["uid"],
            "editorial_content_version": self.plan["editorial_content_version"],
            "tables": urls,
            "resource": self.plan["dataDomainBinding"]["resource"],
            **({"published_projection":self.plan["published_projection"]} if "published_projection" in self.plan else {}),
            "dataset_created": self.receipt("dataset/" + self.dataset),
            "counts": {name: step["rows"] for name, step in self.plan["tables"].items()},
            "row_sha256": {
                name: rows_digest(
                    wire_row(json.loads(self.files[name + ".schema.json"]), json.loads(line))
                    for line in self.files[name + ".ndjson"].splitlines()
                )
                for name in self.plan["tables"]
            },
            "example": self.domain["example"],
        }
        if self.plan.get("nativeEntries"):
            from .domain_google_entries import sync_native_entries

            result["native_entries"] = sync_native_entries(self, receipt=result)
        with self.store._transaction(write=True) as conn:
            current = self.completion_owner(conn, result)
            if not current["binding"]:
                # Only this edge is transferred. Existing children stay attached to the same editorial ID.
                conn.execute("DELETE FROM editorial_hierarchy WHERE domain_id=?", (self.domain["id"],))
                conn.execute("INSERT INTO google_identities VALUES (?,?)", (self.domain["id"], remote["uid"]))
                conn.execute(
                    "INSERT INTO google_hierarchy VALUES (?,?,?)",
                    (
                        self.domain["id"],
                        self.canonical(remote["name"]),
                        self.canonical(remote.get("parentDataDomain", "")),
                    ),
                )
                rev = current["revision"] + 1
                conn.execute(
                    "UPDATE domains SET binding=?, revision=?, status='draft' WHERE id=?",
                    (self.binding, rev, self.domain["id"]),
                )
                _log(
                    conn,
                    self.domain["id"],
                    rev,
                    "google-import",
                    "Verified the Google binding for the published revision.",
                )
            self.save_completion(conn, result)
        return result

    def run(self):
        registry = self.get("https://cloudresourcemanager.googleapis.com/v1/projects/" + self.project)
        self.number = required(registry, "projectNumber")
        if not re.fullmatch(r"[0-9]+", self.number) or self.project not in {
            registry.get("projectId"),
            self.number,
        }:
            raise CatalogError("Could not verify the numeric project identity.")
        if self.plan.get("nativeEntries"):
            from .domain_google_entries import check_index_available

            check_index_available(
                self.session, project=self.project, location=self.location, domain_id=self.domain["id"],
                revision=self.domain["revision"], snapshot=self.plan["sha256"][:24], dataset=self.dataset,
            )
        parent = self.parent()
        remote = self.ensure_domain(parent)
        self.ensure_dataset()
        urls = {key: self.table(key, table) for key, table in self.plan["tables"].items()}
        assignment = self.assignment()
        # Recheck resource identity after potentially long-running loads and permission propagation.
        remote = self.ensure_domain(parent)
        self.ensure_dataset()
        return self.finish(remote, assignment, urls)


def required(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"Google did not confirm the {key} field.")
    return value


def wire_row(fields, row):
    """Encode the published types in BigQuery tabledata.list's ordered f/v representation."""
    values = []
    for field in fields:
        value = row.get(field["name"])
        if value is not None:
            if field["mode"] == "REPEATED":
                value = [{"v": wire_row(field["fields"], item)} for item in value]
            elif field["type"] == "RECORD":
                value = wire_row(field["fields"], value)
            elif field["type"] == "TIMESTAMP":
                instant = datetime.fromisoformat(value)
                value = str((instant - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1))
            elif field["type"] == "BOOLEAN":
                value = str(value).lower()
            else:
                value = str(value)
        values.append({"v": value})
    return {"f": values}


def _completed_request(store, domain_id, project, location, revision, confirmation, scope_mode,
                       google_domain_id, owner_name, native_entries, include_projection):
    """Recover a completed request without regenerating a plan from a newer workspace."""
    from .domain_google_proof import storage_evidence
    from .domain_google_query import _NoPublication, _receipt_for_domain

    with store._transaction() as conn:
        current = store._summary(conn, domain_id)
        domain_home.resolve(current, project, location)
        try:
            receipt = _receipt_for_domain(conn, current, revision, expected_confirmation=confirmation)
        except _NoPublication:
            if revision is not None:
                _revision(current, revision)
            return None
        storage_evidence(receipt, current)
        mode = receipt.get("scope_mode", "data_domain")
        if ((scope_mode is not None and mode != scope_mode)
                or ("published_projection" in receipt) != include_projection
                or bool(receipt.get("native_entries")) != (mode == "entry_group" or native_entries)):
            raise ValueError("The confirmation belongs to different publication options.")
        if google_domain_id is not None and (mode != "data_domain"
                                             or receipt["binding"].rsplit("/", 1)[1] != google_domain_id):
            raise ValueError("The confirmation belongs to a different Google domain destination.")
        if mode == "data_domain":
            owner = _string(owner_name, "owner", 200, True) if owner_name is not None else None
            proof = receipt.get("owner_option_sha256")
            if proof is None and owner is not None and current["revision"] == receipt["revision"]:
                # A legacy receipt can still validate the owner against its original, unchanged plan.
                plan, _ = google_package(store, domain_id, project, location, scope_mode=mode, owner_name=owner,
                                         native_entries=native_entries, google_domain_id=google_domain_id,
                                         include_published_projection=include_projection)
                if plan["confirmation"] == confirmation:
                    proof = _owner_digest(confirmation, owner)
            if ((proof is not None and proof != _owner_digest(confirmation, owner))
                    or (proof is None and owner is not None)):
                raise ValueError("The confirmation cannot verify these owner options for the completed request.")
        return {**receipt, "mode": "previously_published"}


def import_google(
    store,
    domain_id,
    project=None,
    location=None,
    *,
    google_domain_id=None,
    owner_name=None,
    confirmation=None,
    include_published_projection=False,
    scope_mode="data_domain",
    native_entries=False,
    expected_revision=None,
    session=None,
):
    if confirmation is not None:
        if not isinstance(confirmation, str) or not re.fullmatch(r"[0-9a-f]{64}", confirmation):
            raise ValueError("Enter the full SHA-256 digest for the revision and destination.")
        previous = _completed_request(store, domain_id, project, location, expected_revision, confirmation,
                                      scope_mode, google_domain_id, owner_name, native_entries, include_published_projection)
        if previous:
            return previous
    plan, files = google_package(
        store, domain_id, project, location, google_domain_id=google_domain_id, owner_name=owner_name,
        include_published_projection=include_published_projection, scope_mode=scope_mode, native_entries=native_entries,
    )
    if expected_revision is not None:
        _revision(plan["sourceDomain"], expected_revision)
    scope_mode = plan["scopeMode"]
    project, location = plan["destination"]["project"], plan["destination"]["location"]
    target = plan["targetEntryGroup"]["name"] if scope_mode == "entry_group" else plan["targetDomain"]["check"]["url"].removeprefix(KC + "/")
    if confirmation is None:
        return {
            "mode": "preview",
            **plan["destination"],
            "scope_mode": scope_mode,
            "native_entries": plan["nativeEntries"],
            "domain_id": domain_id,
            "revision": plan["sourceDomain"]["revision"],
            "confirmation": plan["confirmation"],
            "target": target,
            "gates": plan["gates"],
            "resource": plan["resource"],
            "rows": {k: v["rows"] for k, v in plan["tables"].items()},
            **({"planned_projection":plan["published_projection"]} if include_published_projection else {}),
        }
    if confirmation != plan["confirmation"]:
        raise ValueError("The confirmation digest does not match the current content, options, owner or destination.")
    if plan["gates"].get("nativeIndexConflict"):
        raise ValueError(
            "A different snapshot already uses this revision’s native entry index. "
            "Use the original publication options or publish a new editorial revision."
        )
    if not plan["gates"]["projectAndLocationWriteEnabled"]:
        raise ValueError("Configure the project and location and enable writes before synchronizing the domain.")
    # Pin the first confirmed destination before making any Google writes.
    # Concurrent first publications to different projects cannot both succeed.
    with store._transaction(write=True) as conn:
        _revision(store._summary(conn, domain_id), plan["sourceDomain"]["revision"])
        domain_home.claim(conn, domain_id, project, location)
    importer = GoogleImport
    if scope_mode == "entry_group":
        from .domain_google_group import GoogleGroupImport

        importer = GoogleGroupImport
    client = importer(
        store, plan, files, project, location, session or domain_provider.google_session(project)
    )
    return client.run()
