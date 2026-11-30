"""Compare workspace revisions with completion receipts in one domain-scoped SQLite snapshot."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from test_domain_google_import import PROJECT, REGION
from test_domain_snapshot_mcp import SnapshotCloud

from knowledge_catalog import domain_google_entries, domain_provider
from knowledge_catalog.domain_google_export import google_package
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.workflow import Workflow


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.db")
    Workflow(tmp_path).configure(project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True)
    cloud = SnapshotCloud()
    monkeypatch.setattr(domain_provider, "google_session", lambda project: cloud)
    monkeypatch.setattr(domain_google_entries, "google_session", lambda project: cloud)
    return store, domain_tools(store), cloud


def publish(api, domain_id, revision):
    args = dict(domain_id=domain_id, expected_revision=revision)
    preview = api["publish_google_snapshot"](**args)
    return api["publish_google_snapshot"](**args, confirmation=preview["confirmation"])


def test_directory_edit_and_comparison_keep_storage_separate_from_workflow(workspace):
    store, api, cloud = workspace
    created = api["request_domain"]("research", "Research", project=PROJECT, location=REGION)
    assert created["domain"]["storage"]["state"] == "workspace_only"
    api["request_domain"]("sibling", "Research", project="another-project", location="europe-west1")
    store.request_domain("legacy", "Old domain")
    before = google_package(store, "research", scope_mode="entry_group")
    receipt = publish(api, "research", 1)
    assert google_package(store, "research", scope_mode="entry_group") == before
    reports = api["open_domain"]("research")["domain"]
    assert reports["storage"]["state"] == "at_google_revision" and reports["google_snapshot_revision"] == 1
    record = dict(kind="glossary", id="concept", title="New pending concept")
    edited = api["domain_action"]("research", "add", 1, record)
    state = edited["domain"]["storage"]
    assert state["state"] == "local_ahead" and state["workspace_revision"] == 2 and state["google_revision"] == 1
    assert state["resource"] == receipt["resource"] and state["scope_mode"] == "entry_group"
    assert state["evidence"] == "registered_publication_receipt"
    assert api["review_domain_content"]("research", 2, status="pending")["total"] == 1
    calls = list(cloud.calls)
    domains = {d["id"]: d for d in api["list_domains"]()["domains"]}
    assert domains["research"]["storage"] == state and domains["research"]["google_snapshot_revision"] == 1
    assert domains["sibling"]["storage"]["state"] == "workspace_only"
    assert domains["legacy"]["storage"]["state"] == "home_unassigned" and domains["legacy"]["project"] is None
    assert domains["sibling"]["storage"]["verification"] is None
    pair = api["compare_domains"]("sibling", "research")["domains"]
    assert [d["storage"] for d in pair] == [domains["sibling"]["storage"], state]
    assert calls == cloud.calls, "directory, workspace, edit and compare must not contact Google"
    check = state["verification"]
    verified = api[check["tool"]](**check["arguments"])
    assert verified["revision"] == 1 and verified["local_revision"] == 2 and verified["dataset"] == state["resource"]
    assert verified["row_sha256"] == state["editorial_row_sha256"]
    with pytest.raises(ValueError, match="confirmation"):
        api[check["tool"]](**{**check["arguments"], "expected_confirmation": "f" * 64})


@pytest.mark.parametrize("damage", ["wrong_scope_uid", "wrong_dataset", "corrupt_json"])
def test_invalid_or_conflicting_registry_never_supplies_another_publication(workspace, damage):
    store, api, _ = workspace
    for did in ("one", "two"):
        api["request_domain"](did, did, project=PROJECT, location=REGION)
    receipt = publish(api, "one", 1)
    check = api["open_domain"]("one")["domain"]["storage"]["verification"]
    with store._transaction(write=True) as conn:
        if damage == "wrong_scope_uid":
            second = {**receipt, "confirmation": "b" * 64, "entry_group_uid": "different-remote-uid"}
            conn.execute("INSERT INTO google_import_receipts VALUES(?,?,?,?)",
                         ("one", receipt["entry_group"], "complete/" + second["confirmation"], json.dumps(second)))
        else:
            broken = "{bad" if damage == "corrupt_json" else json.dumps({**receipt, "resource": "//other-domain/secret"})
            conn.execute("UPDATE google_import_receipts SET value=? WHERE domain_id=? AND step=?",
                         (broken, "one", "complete/" + receipt["confirmation"]))
    directory = {d["id"]: d["storage"] for d in api["list_domains"]()["domains"]}
    assert directory["one"]["state"] == "unresolved" and directory["one"]["verification"] is None
    assert directory["one"]["resource"] is None and "secret" not in str(directory)
    assert directory["two"]["state"] == "workspace_only"
    if damage == "wrong_scope_uid":
        assert api[check["tool"]](**check["arguments"])["row_sha256"] == receipt["row_sha256"]["editorial_content_v1"]


def test_open_domain_cannot_mix_its_revision_with_a_later_publication(workspace, monkeypatch):
    store, api, _ = workspace
    api["request_domain"]("race", "Race", project=PROJECT, location=REGION)
    with closing(sqlite3.connect(store.path)) as conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    writer = domain_tools(DomainStore(store.path))
    def advance():
        writer["domain_action"]("race", "add", 1, {"kind": "glossary", "id": "x", "title": "After opening"})
        publish(writer, "race", 2)
    original = store._snapshot
    def open_during_publication(conn, domain_id):
        result = original(conn, domain_id)
        with ThreadPoolExecutor(1) as pool:
            pool.submit(advance).result(timeout=15)
        return result
    with monkeypatch.context() as patch:
        patch.setattr(store, "_snapshot", open_during_publication)
        opened = api["open_domain"]("race")["domain"]
    assert opened["revision"] == 1 and opened.get("google_snapshot_revision") is None
    assert opened["storage"]["state"] == "workspace_only"
    latest = api["open_domain"]("race")["domain"]
    assert latest["revision"] == latest["storage"]["google_revision"] == 2
