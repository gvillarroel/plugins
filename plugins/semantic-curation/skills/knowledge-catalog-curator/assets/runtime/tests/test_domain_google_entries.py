"""Exercise native catalog isolation, readback, and immutable retries with Google-shaped responses."""

import base64
import gzip
import hashlib
import json
import secrets
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

import pytest

from knowledge_catalog import domain_google_entries as native
from knowledge_catalog.domain_google_editorial import SCHEMA
from knowledge_catalog.gcp import CatalogError


class Catalog:
    def __init__(self, project="my-project", number="1234567890"):
        self.project, self.number = project, number
        self.resources = {}
        self.posts = []
        self.list_pages = 0

    def request(self, session, step, *, missing=False):
        parts = urlsplit(step["url"])
        if parts.hostname == "cloudresourcemanager.googleapis.com":
            return {"projectNumber": self.number, "projectId": self.project}
        name = parts.path.removeprefix("/v1/")
        method = step["method"]
        query = parse_qs(parts.query)
        canonical = name.replace(f"projects/{self.project}/", f"projects/{self.number}/", 1)
        if method == "GET":
            if canonical.endswith("/entries"):
                keys = sorted(k for k in self.resources if k.startswith(canonical + "/"))
                start = int(query.get("pageToken", [0])[0])
                page = keys[start : start + 2]
                self.list_pages += 1
                return {
                    "entries": [
                        {
                            k: self.resources[key][k]
                            for k in ("name", "entryType", "entrySource")
                            if k in self.resources[key]
                        }
                        for key in page
                    ],
                    **({"nextPageToken": str(start + 2)} if len(keys) > start + 2 else {}),
                }
            if canonical not in self.resources and not missing:
                raise AssertionError(f"missing {canonical}")
            return deepcopy(self.resources.get(canonical))
        assert method == "POST"
        k = next(iter(query.values()))[0]
        key = f"{canonical}/{k}"
        if key in self.resources:
            raise native.GoogleHttpError(409, method, step["url"])
        self.posts.append(key)
        resource = dict(deepcopy(step["body"]), name=key, uid=hashlib.sha256(key.encode()).hexdigest()[:32])
        self.resources[key] = resource
        if canonical.endswith("/entries"):
            return resource
        return {
            "done": True,
            "name": f"projects/{self.number}/locations/us-central1/operations/test-op",
            "response": resource,
        }


def snapshot(fake, did):
    stamp = "4" * 24
    args = dict(
        project="my-project",
        location="us-central1",
        domain_id=did,
        revision=7,
        snapshot=stamp,
        dataset=f"kc_{did.replace('-', '_')}_r7_{stamp[:12]}",
    )
    group = native.ensure_group(fake, **args)
    return {
        **args,
        **group,
        "scope_mode": "entry_group",
        "resource": "//bigquery.googleapis.com/projects/my-project/datasets/" + args["dataset"],
        "row_sha256": {native.TABLE: native.rows_digest(native.wire_row(SCHEMA, r) for r in ledger(did))},
        "counts": {native.TABLE: 4},
    }


def ledger(did):
    def row(key, status, value):
        s = json.dumps(value) if value is not None else None
        return dict(
            domain_id=did,
            revision=7,
            content_key=key,
            approval_status=status,
            category="concept",
            label="Common concept",
            content_sha256=hashlib.sha256(s.encode()).hexdigest() if s else None,
            value_json=s,
            is_definition=True,
            is_context=False,
            approved_revision=2 if status == "approved" else None,
            change=None if status == "approved" else "modified",
            description="Definition for this domain",
        )

    return [
        row("term/x", "approved", "Old meaning"),
        row("term/x", "pending", "Proposed meaning"),
        row("term/y", "pending", "Repeated words. " * 12000),
        row("term/z", "pending", None),
    ]


@pytest.fixture
def catalog(monkeypatch):
    fake = Catalog()
    monkeypatch.setattr(native, "google_request", fake.request)
    monkeypatch.setattr(native, "_verified_rows", lambda scope, receipt: ledger(receipt["domain_id"]))
    return fake


def test_write_restore_compare_and_group_filter(catalog):
    a, b = snapshot(catalog, "alpha"), snapshot(catalog, "beta")
    for receipt in [a, b]:
        receipt["native_entries"] = native.sync_native_entries(catalog, receipt=receipt)
    assert a["entry_group"] != b["entry_group"]
    snapshot_posts = list(catalog.posts)
    assert native.sync_native_entries(catalog, receipt=a) == a["native_entries"]
    approved = native.read_native_entries(catalog, receipt=a, approval_status="approved")
    pending = native.read_native_entries(catalog, receipt=b, approval_status="pending")
    assert approved["verified_counts"] == {"approved": 1, "pending": 3}
    assert [r["value_data"] for r in approved["entries"]] == ['"Old meaning"']
    assert {r["domain_id"] for r in pending["entries"]} == {"beta"}
    assert len(pending["entries"]) == 3 and catalog.posts == snapshot_posts
    packed = next(r for r in pending["entries"] if r["content_key"] == "term/y")
    assert packed["value_encoding"] == "gzip-base64"
    raw = gzip.decompress(base64.b64decode(packed["value_data"]))
    assert hashlib.sha256(raw).hexdigest() == packed["value_sha256"]
    assert a["native_entries"]["value_encodings"] == {"json": 2, "gzip-base64": 1, "no-value": 1}
    assert sum("/aspectTypes/" in p for p in catalog.posts) == 1


def test_foreign_group_and_replaced_uid_fail(catalog):
    a, b = snapshot(catalog, "alpha"), snapshot(catalog, "beta")
    with pytest.raises(CatalogError, match="UID or name"):
        native.verify_group(
            catalog,
            **{
                k: v
                for k, v in a.items()
                if k in {"project", "location", "domain_id", "revision", "snapshot", "dataset", "entry_group"}
            },
            entry_group_uid=b["entry_group_uid"],
        )
    catalog.resources[a["entry_group"]]["labels"]["kc_domain"] = "beta"
    with pytest.raises(CatalogError, match="foreign"):
        native.sync_native_entries(catalog, receipt=a)
    assert len(catalog.posts) == 2


def test_tamper_and_partial_publication_fail_closed(catalog):
    a = snapshot(catalog, "alpha")
    a["native_entries"] = native.sync_native_entries(catalog, receipt=a)
    records = [k for k in catalog.resources if "/entries/" in k]
    removed = catalog.resources.pop(records[0])
    with pytest.raises(CatalogError, match="incomplete"):
        native.read_native_entries(catalog, receipt=a)
    # Simulate a retry after an interruption. Previously persisted rows are read, never overwritten.
    native.sync_native_entries(catalog, receipt=a)
    assert catalog.resources[records[0]] == removed
    changed = catalog.resources[records[1]]
    next(iter(changed["aspects"].values()))["data"]["label"] = "incorrect"
    before = len(catalog.posts)
    with pytest.raises(CatalogError, match="differs"):
        native.sync_native_entries(catalog, receipt=a)
    assert before == len(catalog.posts)


def test_bad_scope_and_oversize():
    with pytest.raises(ValueError):
        native.group_name("my-project", "us-central1", "../alpha", 7, "f" * 24)
    value = secrets.token_hex(120000)
    data = native._aspect(
        {"value_json": value}, "//bigquery/table", "projects/p/locations/r/entryGroups/g", "uid"
    )
    assert data["value_encoding"] == "catalog-parts-v1"
    assert json.loads(data["value_data"])["bytes"] == len(value.encode())
    assert data["value_sha256"] == hashlib.sha256(value.encode()).hexdigest()


def test_only_google_generated_group_descriptor_is_omitted(catalog):
    receipt = snapshot(catalog, "alpha")
    group = receipt["entry_group"]
    descriptor = group + "/entries/" + group.rsplit("/", 1)[1] + "_entry"
    resource = {
        "name": descriptor,
        "entryType": "projects/655216118709/locations/global/entryTypes/entrygroup",
        "entrySource": {"system": "Dataplex", "platform": "GCP", "resource": group},
    }
    catalog.resources[descriptor] = resource
    assert native.sync_native_entries(catalog, receipt=receipt)["verified_count"] == 4
    resource["entrySource"]["resource"] = group + "-other"
    with pytest.raises(CatalogError, match="foreign"):
        native.read_native_entries(catalog, receipt=receipt)
    resource["entrySource"]["resource"] = group
    resource["entryType"] = resource["entryType"].replace("655216118709", "1234567890")
    with pytest.raises(CatalogError, match="foreign"):
        native.read_native_entries(catalog, receipt=receipt)


def test_caller_rows_and_portable_gzip_verified(catalog):
    receipt = snapshot(catalog, "alpha")
    native.sync_native_entries(catalog, receipt=receipt)
    rows = ledger("alpha")
    rows[0]["description"] = "Invented"
    with pytest.raises(CatalogError, match="differ"):
        native.read_native_entries(catalog, receipt=receipt, verified_rows=rows)
    key = receipt["entry_group"] + "/entries/" + native._entry_id(rows[2])
    data = next(iter(catalog.resources[key]["aspects"].values()))["data"]
    raw = gzip.decompress(base64.b64decode(data["value_data"]))
    data["value_data"] = base64.b64encode(gzip.compress(raw, compresslevel=1, mtime=100)).decode()
    native.read_native_entries(catalog, receipt=receipt)
    data["value_data"] = base64.b64encode(gzip.compress(raw + b"altered")).decode()
    with pytest.raises(CatalogError, match="differs"):
        native.read_native_entries(catalog, receipt=receipt)


def test_large_native_value_uses_verified_child_entries_and_rehydrates(catalog, monkeypatch):
    a = snapshot(catalog, "alpha")
    b = snapshot(catalog, "beta")
    rows = ledger("alpha")
    # Larger than the real harnesses approved analysis. Force incompressible UTF-8 and
    # cut within a multibyte character to exercise reassembly before text decoding.
    raw_value = '"abc' + "猫" * 26000 + secrets.token_hex(335000) + '"'
    rows[0].update(value_json=raw_value, content_sha256=hashlib.sha256(raw_value.encode()).hexdigest())
    a["row_sha256"][native.TABLE] = native.rows_digest(native.wire_row(SCHEMA, r) for r in rows)
    monkeypatch.setattr(native, "_verified_rows", lambda scope, receipt: rows)
    a["native_entries"] = native.sync_native_entries(catalog, receipt=a)
    count = (len(raw_value.encode()) + native.PART_BYTES - 1) // native.PART_BYTES
    assert a["native_entries"]["value_part_count"] == count
    assert a["native_entries"]["verified_counts"] == {"approved": 1, "pending": 3}
    assert a["native_entries"]["verified_count"] == 4
    parent = a["entry_group"] + "/entries/" + native._entry_id(rows[0])
    parts = [k for k in catalog.posts if "/entries/value-" in k]
    assert len(parts) == count and catalog.posts.index(parent) < catalog.posts.index(parts[0])
    assert (
        native.read_native_entries(catalog, receipt=a, approval_status="approved")["entries"][0]["value_json"]
        == raw_value
    )
    for key in parts:
        child = catalog.resources[key]
        assert child["entrySource"]["labels"]["kc_role"] == "value_part"
        assert child["parentEntry"].rsplit("/", 1)[1] == parent.rsplit("/", 1)[1]
        assert native._size(next(iter(child["aspects"].values()))["data"]) <= native.ASPECT_BUDGET
    before = list(catalog.posts)
    assert native.sync_native_entries(catalog, receipt=a) == a["native_entries"] and catalog.posts == before
    item = catalog.resources.pop(parts[0])
    with pytest.raises(CatalogError, match="incomplete"):
        native.read_native_entries(catalog, receipt=a)
    assert native.sync_native_entries(catalog, receipt=a) == a["native_entries"]
    child = catalog.resources[parts[0]]
    assert child == item
    child["parentEntry"] = b["entry_group"] + "/entries/" + native._entry_id(rows[0])
    with pytest.raises(CatalogError, match="differs"):
        native.read_native_entries(catalog, receipt=a)
    child["parentEntry"] = item["parentEntry"]
    next(iter(child["aspects"].values()))["data"]["value_data"] = "YWJj"
    with pytest.raises(CatalogError, match="differs"):
        native.read_native_entries(catalog, receipt=a)
