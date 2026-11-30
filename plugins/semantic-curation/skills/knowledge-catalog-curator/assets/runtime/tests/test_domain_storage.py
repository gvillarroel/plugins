"""Compare workspace revisions with completion receipts in one domain-scoped SQLite snapshot."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest
from test_domain_google_import import PROJECT, REGION
from test_domain_snapshot_mcp import SnapshotCloud

from knowledge_catalog import domain_google_entries, domain_provider
from knowledge_catalog.domain_google_export import google_package
from knowledge_catalog.domain_google_sync import sync_once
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


@pytest.mark.parametrize("damage", ["wrong_scope_uid", "wrong_dataset", "corrupt_json", "malformed_digest_map"])
def test_invalid_or_conflicting_registry_never_supplies_another_publication(workspace, damage):
    store, api, _ = workspace
    for did in ("one", "two"):
        api["request_domain"](did, did, project=PROJECT, location=REGION)
    receipt = publish(api, "one", 1)
    check = api["open_domain"]("one")["domain"]["storage"]["verification"]
    with store._transaction(write=True) as conn:
        if damage in ("wrong_scope_uid", "malformed_digest_map"):
            second = {**receipt, "confirmation": "b" * 64, "entry_group_uid": "different-remote-uid"}
            if damage == "malformed_digest_map":
                second["row_sha256"] = []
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


@pytest.mark.parametrize("mode", ["entry_group", "bound", "new_formal"])
def test_google_completion_survives_edit_after_final_write(workspace, monkeypatch, mode):
    from knowledge_catalog.domain_google_import import import_google

    store, api, cloud = workspace
    did = "proposal"
    binding = f"projects/{PROJECT}/locations/{REGION}/dataDomains/{did}"
    if mode == "bound":
        cloud.domains[binding] = {"name": binding, "uid": "registered-uid"}
        monkeypatch.setattr(domain_provider, "domain_context", lambda resource: cloud.domains[resource])
    store.request_domain(did, "Proposal", project=PROJECT, location=REGION,
                         binding=binding if mode == "bound" else "")
    writer = domain_tools(DomainStore(store.path))
    original = domain_google_entries.sync_native_entries
    def edit_after_verified_index(session, *, receipt):
        result = original(session, receipt=receipt)
        writer["domain_action"](did, "add", 1, {"kind": "glossary", "id": "later", "title": "Pending change"})
        return result
    monkeypatch.setattr(domain_google_entries, "sync_native_entries", edit_after_verified_index)
    args = dict(scope_mode="entry_group" if mode == "entry_group" else "data_domain",
                expected_revision=1, native_entries=True, session=cloud,
                owner_name="Ana" if mode == "new_formal" else None)
    preview = import_google(store, did, **args)
    receipt = import_google(store, did, confirmation=preview["confirmation"], **args)
    assert receipt["revision"] == 1 and receipt["resource"] == preview["resource"]
    after = api["open_domain"](did)["domain"]
    assert after["revision"] == (3 if mode == "new_formal" else 2)
    assert after["storage"]["state"] == "local_ahead" and after["storage"]["google_revision"] == 1
    assert api["review_domain_content"](did, after["revision"], status="pending")["total"] >= 1
    result = api["read_google_domain_content"](did, expected_revision=1, status="pending")
    assert all(row["label"] != "Pending change" for row in result["rows"])
    if mode != "entry_group":
        assert after["binding"] == binding and after["google_uid"] == receipt["uid"]
    calls = list(cloud.calls)
    repeated = import_google(store, did, confirmation=preview["confirmation"], **args)
    assert repeated == {**receipt, "mode": "previously_published"}
    if mode == "new_formal":
        for wrong in ({"owner_name": "Another owner"}, {"google_domain_id": "another-domain"},
                      {"scope_mode": "entry_group"}, {"native_entries": False}):
            with pytest.raises(ValueError, match="confirmation"):
                import_google(store, did, confirmation=preview["confirmation"], **{**args, **wrong})
    assert cloud.calls == calls


def test_edit_before_native_index_upload_blocks_remaining_google_writes(workspace, monkeypatch):
    store, api, cloud = workspace
    did = "unfinished"
    store.request_domain(did, "Unfinished", project=PROJECT, location=REGION)
    store.domain_action(did, "add", 1, {"kind": "glossary", "id": "first", "title": "Original term"})
    original = domain_google_entries.sync_native_entries
    prior = []
    def before_index(session, *, receipt):
        store.domain_action(did, "add", 2, {"kind": "glossary", "id": "second", "title": "Later term"})
        prior.extend(cloud.calls)
        return original(session, receipt=receipt)
    monkeypatch.setattr(domain_google_entries, "sync_native_entries", before_index)
    with pytest.raises(ValueError, match="revision changed"):
        publish(api, did, 2)
    assert prior and all(method == "GET" for method, _ in cloud.calls[len(prior):])
    assert api["open_domain"](did)["domain"]["storage"]["state"] == "workspace_only"


@pytest.mark.parametrize("bound", [False, True])
def test_exact_published_retry_after_edit_never_writes_or_consults_another_domain(workspace, monkeypatch, bound):
    store, api, cloud = workspace
    binding = f"projects/{PROJECT}/locations/{REGION}/dataDomains/alpha"
    if bound:
        cloud.domains[binding] = {"name": binding, "uid": "stable"}
        monkeypatch.setattr(domain_provider, "domain_context", lambda resource: cloud.domains[resource])
    for did, project in (("alpha", PROJECT), ("beta", "another-project")):
        store.request_domain(did, "Same name", project=project, location=REGION, binding=binding if bound and did == "alpha" else "")
    args = dict(domain_id="alpha", expected_revision=1, native_entries=True, include_published_projection=True)
    preview = api["publish_google_snapshot"](**args)
    args["confirmation"] = preview["confirmation"]
    original = api["publish_google_snapshot"](**args)
    for did in ("alpha", "beta"):
        store.domain_action(did, "add", 1, {"kind": "glossary", "id": "new", "title": "Pending"})
    calls = list(cloud.calls)
    again = api["publish_google_snapshot"](**args)
    assert again == {**original, "mode": "previously_published"}
    assert api["open_domain"]("alpha")["domain"]["storage"]["state"] == "local_ahead"
    for change in ({"domain_id": "beta"}, {"expected_revision": 3}, {"confirmation": "0" * 64},
                   {"project": "another-project"}, {"location": "europe-west1"},
                   {"include_published_projection": False}, {"confirmation": None}):
        with pytest.raises(ValueError):
            api["publish_google_snapshot"](**{**args, **change})
    if bound:
        with pytest.raises(ValueError, match="options"):
            api["publish_google_snapshot"](**{**args, "native_entries": False})
    assert cloud.calls == calls


@pytest.mark.parametrize("damage", ["neighbor_group", "neighbor_dataset", "future_revision", "wrong_step",
                                     "unverified_index_uid", "mixed_formal_identity", "index_table", "index_digest"])
def test_legacy_home_migration_requires_evidence_of_this_domain(workspace, tmp_path, damage):
    store, api, _ = workspace
    for did in ("legacy", "neighbor"):
        store.request_domain(did, "Same title", project=PROJECT, location=REGION)
    valid = publish(api, "legacy", 1)
    sibling = publish(api, "neighbor", 1)
    original = json.loads(json.dumps(valid))
    step = "complete/" + valid["confirmation"]
    if damage == "neighbor_group":
        valid["entry_group"] = sibling["entry_group"]
    elif damage == "neighbor_dataset":
        valid["resource"] = sibling["resource"]
    elif damage == "future_revision":
        valid["revision"] = 3
    elif damage == "wrong_step":
        step = "complete/" + "a" * 64
    elif damage == "unverified_index_uid":
        valid["entry_group_uid"] = "substituted"
    elif damage == "index_table":
        valid["native_entries"]["table_resource"] = sibling["native_entries"]["table_resource"]
    elif damage == "index_digest":
        valid["native_entries"]["row_sha256"] = "0" * 64
    else:
        valid["binding"] = f"projects/another-project/locations/{REGION}/dataDomains/neighbor"
    old = DomainStore(tmp_path / "legacy" / "offline.db")
    old.request_domain("legacy", "Same title")
    with old._transaction(write=True) as conn:
        conn.execute("INSERT INTO google_import_receipts VALUES (?,?,?,?)",
                     ("legacy", valid["entry_group"], step, json.dumps(valid)))
    after = DomainStore(old.path).open_domain("legacy")["domain"]
    assert after["project"] is None and after["revision"] == 1
    assert after["storage"]["google_revision"] is None and after["storage"]["verification"] is None
    with old._transaction(write=True) as conn:
        conn.execute("DELETE FROM google_import_receipts WHERE domain_id='legacy'")
        conn.execute("INSERT INTO google_import_receipts VALUES (?,?,?,?)", ("legacy", original["entry_group"],
                     "complete/" + original["confirmation"], json.dumps(original)))
    migrated = DomainStore(old.path).open_domain("legacy")["domain"]
    assert migrated["project"] == PROJECT and migrated["storage"]["state"] == "at_google_revision"


@pytest.mark.parametrize("already_watching", [False, True])
def test_sync_worker_needs_verified_completion_before_reporting_success(workspace, already_watching):
    store, api, cloud = workspace
    for did, project in (("tracked", PROJECT), ("other", "another-project")):
        store.request_domain(did, "Same", project=project, location=REGION)
    receipt = publish(api, "tracked", 1)
    if already_watching:
        assert sync_once(store, "tracked", session=cloud)["state"] == "synchronized"
    with store._transaction(write=True) as conn:
        invalid = {**receipt, "entry_group_uid": "replaced"}
        conn.execute("UPDATE google_import_receipts SET value=? WHERE domain_id=? AND step=?",
                     (json.dumps(invalid), "tracked", "complete/" + receipt["confirmation"]))
    calls = list(cloud.calls)
    with pytest.raises(ValueError, match="entry group"):
        sync_once(store, "tracked", session=cloud)
    with store._transaction() as conn:
        checkpoint = conn.execute("SELECT * FROM google_sync_checkpoints WHERE domain_id='tracked'").fetchone()
        assert checkpoint["state"] == "retry" and checkpoint["last_error"]
        assert not conn.execute("SELECT 1 FROM google_sync_checkpoints WHERE domain_id='other'").fetchone()
    assert api["open_domain"]("tracked")["domain"]["storage"]["state"] == "unresolved"
    assert cloud.calls == calls


def test_missing_registered_receipt_cannot_replay_synchronized_checkpoint(workspace):
    store, api, cloud = workspace
    store.request_domain("tracked", "Tracked", project=PROJECT, location=REGION)
    receipt = publish(api, "tracked", 1)
    before = sync_once(store, "tracked", session=cloud)
    with store._transaction(write=True) as conn:
        conn.execute("DELETE FROM google_import_receipts WHERE domain_id=? AND step=?",
                     ("tracked", "complete/" + receipt["confirmation"]))
    calls = list(cloud.calls)
    for _ in range(2):
        with pytest.raises(ValueError, match="registered completion"):
            sync_once(store, "tracked", session=cloud)
    assert before["completed_confirmation"] == receipt["confirmation"] and cloud.calls == calls


def test_legacy_worker_checkpoint_recovers_its_digest_from_a_real_receipt(workspace):
    store, api, cloud = workspace
    store.request_domain("tracked", "Tracked", project=PROJECT, location=REGION)
    receipt = publish(api, "tracked", 1)
    sync_once(store, "tracked", session=cloud)
    with store._transaction(write=True) as conn:
        conn.execute("ALTER TABLE google_sync_checkpoints DROP COLUMN completed_confirmation")
    calls = list(cloud.calls)
    migrated = sync_once(DomainStore(store.path), "tracked", session=cloud)
    assert migrated["state"] == "synchronized" and migrated["completed_confirmation"] == receipt["confirmation"]
    assert cloud.calls == calls


def test_late_worker_error_cannot_replace_another_clients_completed_checkpoint(workspace, monkeypatch):
    from knowledge_catalog import domain_google_sync

    store, _, cloud = workspace
    other = DomainStore(store.path)
    store.request_domain("tracked", "Tracked", project=PROJECT, location=REGION)
    in_flight, published = Event(), Event()
    original = domain_google_sync.import_google
    def interleave(client, *args, **kwargs):
        if client is other and kwargs.get("confirmation"):
            in_flight.set()
            assert published.wait(20)
            raise RuntimeError("Interrupted client")
        return original(client, *args, **kwargs)
    monkeypatch.setattr(domain_google_sync, "import_google", interleave)
    with ThreadPoolExecutor(1) as pool:
        old = pool.submit(sync_once, other, "tracked", session=cloud)
        try:
            assert in_flight.wait(20)
            finished = sync_once(store, "tracked", session=cloud)
        finally:
            published.set()
        with pytest.raises(RuntimeError, match="Interrupted client"):
            old.result(timeout=20)
    with store._transaction() as conn:
        persisted = dict(conn.execute("SELECT * FROM google_sync_checkpoints").fetchone())
    assert persisted == finished and persisted["state"] == "synchronized" and persisted["last_error"] is None
