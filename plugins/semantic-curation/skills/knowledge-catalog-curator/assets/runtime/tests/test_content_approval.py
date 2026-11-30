from concurrent.futures import ThreadPoolExecutor

import pytest
from test_domain_ontology import apply, create_domain, document, documents, revision, stage

from knowledge_catalog.domain_approval import (
    apply_domain_approval,
    content_review,
    preview_domain_approval,
    review_domain_content,
    status_for,
)
from knowledge_catalog.domains import DomainStore


def approve(store, domain, rev, *, keys=None, baseline=False):
    proposal = preview_domain_approval(store, domain, rev, keys=keys, baseline=baseline,
                                       reviewer="Editor", note="Reviewed the cited material.")
    return apply_domain_approval(store, domain, rev, proposal["proposal_id"])


def test_baseline_is_explicit_scoped_persistent_and_counts_definitions(tmp_path):
    path = tmp_path / "catalog.sqlite"
    store = DomainStore(path)
    for name in ("library", "lending"):
        store.request_domain(name, name, description="The collection.")
        items = [("context", "entry", "Overview"), ("glossary", "entry", "Term"),
                 ("taxonomy", "subject", "Product profile"), ("taxonomy", "finding", "Feature assessment"),
                 ("source", "guide", "Document"), ("taxonomy", "policy", "Classification value")]
        for i, (kind, key, subtype) in enumerate(items, start=1):
            store.domain_action(name, "add", i, dict(kind=kind, id=key, title=key, subtype=subtype))
    original = review_domain_content(store, "library", 7, kind="definition", limit=1)
    assert original["total"] == 2 and len(original["rows"]) == 1
    assert original["counts"] == {"approved": 0, "pending": 7}
    assert original["context"] == {"status": "pending", "pending": 2, "approved": 0}
    legacy = store.open_domain("library")
    del legacy["content_review"]
    assert content_review(legacy)["definitions"] == {"approved": 0, "pending": 2}
    decision = approve(store, "library", 7, baseline=True)
    assert decision["baseline_revision"] == 7 and decision["applied_revision"] == 8
    reopened = DomainStore(path).open_domain("library")
    state = reopened["content_review"]
    assert state["entries"]["record/glossary/entry"] == {"status": "approved"}
    assert state["counts"] == {"approved": 7, "pending": 0} and state["context"]["status"] == "approved"
    assert status_for(reopened, "record/glossary/entry") == "approved"
    assert review_domain_content(store, "lending", 7)["counts"] == original["counts"]
    assert not review_domain_content(store, "library", status="pending")["rows"]
    row = review_domain_content(store, "library", kind="glossary")["rows"][0]
    assert (row["reviewer"], row["approved_revision"], row["reviewed_revision"]) == ("Editor", 8, 7)
    with pytest.raises(ValueError):
        preview_domain_approval(store, "library", 8, baseline=True)
    with pytest.raises(ValueError):
        apply_domain_approval(store, "lending", 7, decision["proposal_id"])
    with pytest.raises(ValueError):
        preview_domain_approval(store, "lending", 7, keys=["record/context/missing"])
    with pytest.raises(ValueError):
        content_review({**reopened, "domain": {**reopened["domain"], "id": "lending"}})


def test_changes_remain_pending_after_revert_or_recreation_and_retry_is_safe(tmp_path):
    store = DomainStore(tmp_path / "db")
    store.request_domain("work", "Work", description="Original scope.")
    entry = dict(kind="glossary", id="agent", title="Agent", description="Original definition.")
    store.domain_action("work", "add", 1, entry)
    baseline = approve(store, "work", 2, baseline=True)
    key = "record/glossary/agent"
    store.domain_action("work", "edit", 3, {**entry, "description": "Changed."})
    assert status_for(store.open_domain("work"), key) == "pending"
    store.domain_action("work", "edit", 4, entry)
    assert status_for(store.open_domain("work"), key) == "pending"
    preview = preview_domain_approval(store, "work", 5, [key])
    store.domain_action("work", "remove", 5, {"id": "agent", "kind": "glossary"})
    store.domain_action("work", "add", 6, entry)
    assert status_for(store.open_domain("work"), key) == "pending"
    with pytest.raises(ValueError):
        apply_domain_approval(store, "work", 5, preview["proposal_id"])
    second = preview_domain_approval(store, "work", 7, [key], reviewer="Owner")
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: apply_domain_approval(store, "work", 7, second["proposal_id"]), range(2)))
    assert sorted(r["already_applied"] for r in results) == [False, True]
    assert all(r["applied_revision"] == 8 for r in results)
    repeated = apply_domain_approval(store, "work", 2, baseline["proposal_id"])
    assert repeated["applied_revision"] == 3 and repeated["revision"] == 8
    store.domain_action("work", "update", 8, {"description": "Updated scope."})
    assert review_domain_content(store, "work", 9)["context"]["status"] == "pending"
    assert status_for(store.open_domain("work"), key) == "approved"


def test_new_sources_leave_pinned_topic_and_preexisting_entries_approved(tmp_path):
    store = DomainStore(tmp_path / "db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    base = revision(store)
    approve(store, "tools", base, baseline=True)
    new = document("fresh", "A new specimen has a local client.")
    store.semantic._save_web_pages("tools", base + 1, [new])
    state = store.open_domain("tools")
    assert status_for(state, "topic/task-runtimes/analysis") == "approved"
    assert status_for(state, "topic/task-runtimes/concept/worker") == "approved"
    assert status_for(state, "topic/task-runtimes/relation/worker/executes/task") == "approved"
    assert status_for(state, "record/source/fresh") == "pending"
    queued = review_domain_content(store, "tools", status="pending")
    assert queued["total"] == 1 and queued["rows"][0]["evidence"][0]["sha256"] == new["sha256"]
    changes = [{"kind": "glossary", "id": "client", "title": "Client", "description": "A client in this specimen.",
                "source_id": "fresh", "locator": "p1", "quote": new["text"]}]
    proposal = store.semantic.preview_semantic_changes("tools", base + 2, changes)
    store.semantic.apply_semantic_changes("tools", base + 2, proposal["proposal_id"])
    queue = review_domain_content(store, "tools", kind="definition", status="pending")
    assert [r["key"] for r in queue["rows"]] == ["record/glossary/client"]
    assert queue["rows"][0]["evidence"][0]["quote"] == new["text"]
    assert queue["definitions"]["pending"] == 1 and queue["context"]["status"] == "approved"

def test_literal_title_and_key_search_precedes_pagination_and_preserves_domain_filters(tmp_path):
    store = DomainStore(tmp_path / "review.sqlite3")
    for name in ("catalog", "neighbor"):
        store.request_domain(name, name)
        for number in range(12):
            title = "Café 100% Straße" if number >= 9 else "Early unrelated term"
            store.domain_action(name, "add", number + 1, {
                "kind": "glossary", "id": f"term-{number:02d}", "title": title,
                "description": f"Definition from {name}."})

    search = dict(status="pending", kind="definition", change="added", query="CAFÉ 100% STRASSE")
    first = review_domain_content(store, "catalog", 13, offset=0, limit=2, **search)
    last = review_domain_content(store, "catalog", 13, offset=2, limit=2, **search)
    assert first["total"] == last["total"] == 3
    assert [r["key"] for r in first["rows"] + last["rows"]] == [f"record/glossary/term-{i:02d}" for i in (9, 10, 11)]
    assert all(r["description"] == "Definition from catalog." for r in first["rows"] + last["rows"])
    assert first["query"] == search["query"]
    assert review_domain_content(store, "catalog", query="te_m")["total"] == 0
    assert review_domain_content(store, "catalog", query="Definition from catalog.")["total"] == 0
    key = last["rows"][0]["key"]
    approve(store, "catalog", 13, keys=[key])
    assert review_domain_content(store, "catalog", 14, status="approved", kind="glossary", query="TERM-11")["total"] == 1
    assert review_domain_content(store, "catalog", 14, status="pending", query=key)["rows"] == []
    assert review_domain_content(store, "neighbor", 13, status="pending", query=key)["total"] == 1
    with pytest.raises(ValueError):
        review_domain_content(store, "catalog", 13, query="café")
    with pytest.raises(ValueError, match="160 characters"):
        review_domain_content(store, "catalog", query="x" * 161)
