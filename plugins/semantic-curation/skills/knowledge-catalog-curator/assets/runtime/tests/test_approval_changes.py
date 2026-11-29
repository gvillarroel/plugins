import sqlite3

import pytest

from knowledge_catalog import domain_ontology
from knowledge_catalog.domain_approval import (
    apply_domain_approval, approved_content_base, preview_domain_approval, review_domain_content, snapshot_approval_delta,
)
from knowledge_catalog.domain_report import report_snapshot
from knowledge_catalog.domains import DomainStore
from test_content_approval import approve
from test_domain_ontology import apply, create_domain, documents, graph, model, revision, stage


def domain_with_terms(path):
    store = DomainStore(path)
    store.request_domain("tools", "Tools", description="Approved scope.")
    for index, key in enumerate(("agent", "client"), start=1):
        store.domain_action("tools", "add", index, dict(kind="glossary", id=key, title=key.title(),
                                                       description="Approved " + key + "."))
    approve(store, "tools", 3, baseline=True)
    return store


def changes(store):
    store.domain_action("tools", "edit", 4, dict(kind="glossary", id="agent", title="Agent", description="Revised agent."))
    store.domain_action("tools", "remove", 5, dict(kind="glossary", id="client"))
    store.domain_action("tools", "add", 6, dict(kind="context", id="usage", title="Usage", description="New scope."))


def test_scoped_delta_restores_approved_values_and_accepts_deletions(tmp_path):
    path = tmp_path / "catalog.db"
    store = domain_with_terms(path)
    changes(store)
    store = DomainStore(path)
    state = store.open_domain("tools")["content_review"]
    assert state["change_counts"] == {"added": 1, "modified": 1, "deleted": 1}
    assert state["definitions"] == {"pending": 2, "approved": 0}
    report = report_snapshot(store, "tools")
    delta = snapshot_approval_delta(report)
    assert (delta["domain_id"], delta["revision"], delta["baseline_revision"]) == ("tools", 7, 3)
    entries = {r["change"]: r for r in delta["rows"]}
    assert entries["added"]["before"] is None and entries["added"]["after"]["description"] == "New scope."
    mod = entries["modified"]
    assert mod["last_approved_revision"] == 4 and mod["before"]["description"] == "Approved agent."
    assert mod["changed_fields"] == [dict(field="description", before="Approved agent.", after="Revised agent.")]
    removed = entries["deleted"]
    assert removed["after"] is None and removed["before"]["description"] == "Approved client."
    assert review_domain_content(store, "tools", change="deleted")["rows"] == [removed]
    approved, keys = approved_content_base(report)
    assert keys == {mod["key"], removed["key"]}
    assert {(r["id"], r["description"]) for r in approved["items"] if r["kind"] == "glossary"} == {
        ("client", "Approved client."), ("agent", "Approved agent.")}
    assert {r["id"] for r in report["items"]} == {"usage", "agent"}
    same = preview_domain_approval(store, "tools", 7, [removed["key"]])
    assert same["changes"][0]["before"]["label"] == "Client"
    first = apply_domain_approval(store, "tools", 7, same["proposal_id"])
    assert first["approved_count"] == 1 and apply_domain_approval(store, "tools", 7, same["proposal_id"])["already_applied"]
    assert review_domain_content(store, "tools", change="deleted")["total"] == 0
    store.domain_action("tools", "add", 8, dict(kind="glossary", id="client", title="Client", description="Approved client."))
    assert review_domain_content(store, "tools", kind="glossary", change="added")["rows"][0]["before"] is None
    store.domain_action("tools", "remove", 9, dict(kind="glossary", id="client"))
    assert review_domain_content(store, "tools", change="deleted")["total"] == 0
    approve(store, "tools", 10, keys=[mod["key"]])
    store.domain_action("tools", "edit", 11, dict(kind="glossary", id="agent", title="Agent", description="Third version."))
    latest = review_domain_content(store, "tools", change="modified")["rows"][0]
    assert latest["before"]["description"] == "Revised agent." and latest["last_approved_revision"] == 11


def test_legacy_digest_migration_recovers_proven_history_and_marks_unknown(tmp_path):
    path = tmp_path / "catalog.db"
    store = domain_with_terms(path)
    prior = store.open_domain("tools")
    changes(store)
    import json
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE content_approved_values")
        # This legacy publication contains one old term, but no copy of the second definition.
        conn.execute("INSERT INTO releases VALUES(?,?,?)", ("tools", 4, json.dumps(
            {**prior, "items": [i for i in prior["items"] if i["id"] == "client"]})))
    store = DomainStore(path)
    report = report_snapshot(store, "tools")
    rows = {r["change"]: r for r in report["approval_delta"]["rows"]}
    assert rows["modified"]["before"] is None and not rows["modified"]["before_available"]
    assert rows["modified"]["after"]["description"] == "Revised agent." and rows["modified"]["last_approved_sha256"]
    assert rows["deleted"]["before"]["description"] == "Approved client."
    assert approved_content_base(report)[1] == {"record/glossary/client"}
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(value),COUNT(*) FROM content_approved_values").fetchone() == (2, 3)
    # A compact saved pre-migration review does not establish whether this was new or modified.
    snap = store.open_domain("tools")
    del snap["content_review"]["entries"]["record/glossary/agent"]["change"]
    offline = snapshot_approval_delta(snap)
    assert offline["counts"]["unknown"] == 1
    with pytest.raises(ValueError):
        snapshot_approval_delta({**report, "domain": {**report["domain"], "id": "other"}})


def test_replaced_graph_restores_approved_analysis_and_changed_definitions(tmp_path):
    store = DomainStore(tmp_path / "graph.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    old = apply(store)["analysis_revision"]
    approve(store, "tools", revision(store), baseline=True)
    changed = model()
    changed["concepts"][0]["definition"] = "Runs an assigned action."
    new = domain_ontology.preview_domain_ontology(store, "tools", "task-runtimes", revision(store), changed)
    domain_ontology.apply_domain_ontology(store, "tools", "task-runtimes", revision(store), new["proposal_id"])
    report = report_snapshot(store, "tools")
    key = "topic/task-runtimes/concept/worker"
    delta = next(r for r in report["approval_delta"]["rows"] if r["key"] == key)
    assert delta["before"]["description"] == "Canonical worker." and delta["after"]["description"] == "Runs an assigned action."
    restored, keys = approved_content_base(report)
    assert key in keys and restored["ontology_models"]["task-runtimes"]["analysis_revision"] == old
    assert report["ontology_models"]["task-runtimes"]["analysis_revision"] != old
    analysis = next(r for r in report["approval_delta"]["rows"] if r["category"] == "analysis")
    assert {"field": "model.concepts[worker].definition", "before": "Canonical worker.",
            "after": "Runs an assigned action."} in analysis["changed_fields"]


def test_a_changed_observation_is_visible_despite_identical_schema_ids(tmp_path):
    store = DomainStore(tmp_path / "graph.db")
    create_domain(store)
    docs = documents()
    store.semantic._save_web_pages("tools", revision(store), docs)
    stage(store)
    apply(store)
    approve(store, "tools", revision(store), baseline=True)
    revised = graph(docs[0])
    stage_id = domain_ontology.stage_source_ontology(store, "tools", "task-runtimes", revision(store), revised)["stage_id"]
    revised["observations"][0]["qualifier"] = "Hosted edition only."
    domain_ontology.stage_source_ontology(store, "tools", "task-runtimes", revision(store), revised, stage_id)
    apply(store)
    result = review_domain_content(store, "tools", change="modified", kind="analysis")
    diff = result["rows"][0]["changed_fields"]
    assert {"field": "sources[alpha-reference].observations[alpha/worker].qualifier",
            "before": "Reference product", "after": "Hosted edition only."} in diff
    assert all(r["field"] != "content_sha256" for r in diff)
