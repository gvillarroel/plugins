"""Cloud round-trips for effective approvals and candidate changes in a draft revision."""

import pytest
from test_approval_changes import changes, domain_with_terms
from test_content_approval import approve
from test_domain_google_import import PROJECT, REGION, Cloud, confirmed
from test_domain_ontology import apply, create_domain, documents, model, revision, stage

from knowledge_catalog import domain_ontology
from knowledge_catalog.domain_approval import review_domain_content
from knowledge_catalog.domain_google_editorial import TABLE
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_restore import _restore_google, restore_google
from knowledge_catalog.domain_google_sync import sync_once
from knowledge_catalog.domain_report import report_snapshot
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow


def test_pending_add_modify_delete_and_effective_approval_survive_cloud_roundtrip(tmp_path):
    store = domain_with_terms(tmp_path / "source.db")
    changes(store)
    original = report_snapshot(store, "tools")
    cloud = Cloud()
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )
    receipt = import_google(store, "tools", PROJECT, REGION, session=cloud, **confirmed(store, "tools"))
    assert receipt["revision"] == 7
    rows = _restore_google(None, receipt, session=cloud, read_content=True)["rows"]
    by_version = {(r["content_key"], r["approval_status"]): r for r in rows}
    assert len(by_version) == len(rows) == 6
    assert by_version["record/context/usage", "pending"]["change"] == "added"
    assert by_version["record/glossary/agent", "approved"]["description"] == "Approved agent."
    assert by_version["record/glossary/agent", "pending"]["description"] == "Revised agent."
    assert by_version["record/glossary/agent", "pending"]["change"] == "modified"
    assert by_version["record/glossary/client", "approved"]["description"] == "Approved client."
    deletion = by_version["record/glossary/client", "pending"]
    assert deletion["change"] == "deleted" and deletion["value_json"] is None
    restore = DomainStore(tmp_path / "restored.db")
    result = restore_google(restore, receipt, session=cloud)
    assert result["domain"]["status"] == "draft" and result["domain"]["revision"] == 7
    recovered = report_snapshot(restore, "tools")
    assert recovered["content_review"] == original["content_review"]
    assert recovered["approval_delta"] == original["approval_delta"]
    assert review_domain_content(restore, "tools", status="pending")["total"] == 3
    cloud.tables[next(k for k in cloud.tables if k[1] == TABLE)][1][0]["domain_id"] = "foreign"
    with pytest.raises(CatalogError, match="digest"):
        _restore_google(None, receipt, session=cloud, read_content=True)


def test_opted_in_domain_resumes_and_tracks_next_edits_across_restarts(tmp_path):
    store = domain_with_terms(tmp_path / "source.db")
    store.request_domain("untouched", "Untouched")
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )
    cloud = Cloud()
    args = dict(scope_mode="data_domain", owner_name="Ana", session=cloud)
    cloud.forbid_binding = True
    with pytest.raises(CatalogError, match="403"):
        sync_once(store, "tools", PROJECT, REGION, **args)
    with store._transaction() as conn:
        assert conn.execute("SELECT state FROM google_sync_checkpoints").fetchone()[0] == "retry"
    cloud.forbid_binding = False
    store = DomainStore(store.path)
    first = sync_once(store, "tools", PROJECT, REGION, **args)
    assert first["completed_revision"] == 4 and first["requested_revision"] == 5  # DataDomain linkage
    assert sync_once(store, "tools", PROJECT, REGION, **args)["state"] == "synchronized"
    writes = list(cloud.writes)
    store.domain_action("untouched", "add", 1, dict(kind="glossary", id="new", title="New"))
    assert sync_once(store, "tools", PROJECT, REGION, **args)["completed_revision"] == 5
    assert cloud.writes == writes
    store.domain_action("tools", "edit", 5, dict(kind="glossary", id="agent", title="Updated"))
    with store._transaction() as conn:
        assert [
            tuple(r)
            for r in conn.execute(
                "SELECT domain_id,requested_revision,completed_revision,state FROM google_sync_checkpoints"
            )
        ] == [("tools", 6, 5, "pending")]
    state = sync_once(DomainStore(store.path), "tools", PROJECT, REGION, **args)
    assert state["completed_revision"] == 6 and state["state"] == "synchronized"
    assert all(dataset.startswith("kc_tools_") for dataset in cloud.datasets)


def test_previous_published_graph_and_approved_concepts_survive_pending_revision(tmp_path):
    store = DomainStore(tmp_path / "graph.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    approve(store, "tools", revision(store), baseline=True)
    store.domain_action("tools", "review", revision(store))
    store.domain_action("tools", "publish", revision(store))
    last_release = revision(store)
    updated = model()
    updated["concepts"][0]["definition"] = "Runs an assigned action."
    proposal = domain_ontology.preview_domain_ontology(
        store, "tools", "task-runtimes", revision(store), updated
    )
    domain_ontology.apply_domain_ontology(
        store, "tools", "task-runtimes", revision(store), proposal["proposal_id"]
    )
    expected_delta = report_snapshot(store, "tools")["approval_delta"]
    cloud = Cloud()
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )
    receipt = import_google(store, "tools", PROJECT, REGION, session=cloud, **confirmed(store, "tools"))
    restore = DomainStore(tmp_path / "restore.db")
    snapshot = restore_google(restore, receipt, session=cloud)
    assert snapshot["domain"]["published_revision"] == last_release
    assert report_snapshot(restore, "tools")["approval_delta"] == expected_delta
    with restore._transaction() as db:
        assert db.execute("SELECT count(*) FROM ontology_analyses WHERE domain_id='tools'").fetchone()[0] == 2
