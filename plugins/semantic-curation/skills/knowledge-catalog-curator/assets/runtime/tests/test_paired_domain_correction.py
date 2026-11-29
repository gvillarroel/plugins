"""Exercise conversational edits spanning the topic graph and an editorial record."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from test_domain_ontology import create_domain, documents, graph, model, revision, stage

from knowledge_catalog import domain_ontology
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore


@pytest.fixture
def prepared(tmp_path):
    store = DomainStore(tmp_path / "correction.sqlite3")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    ref = documents()[0]
    change = dict(
        kind="glossary",
        id="worker",
        title="Worker",
        description="An executor of tasks.",
        source_id=ref["id"],
        locator="p1",
        quote="The worker executes tasks remotely.",
    )
    base = revision(store)
    scope = dict(domain_id="tools", topic_id="task-runtimes", expected_revision=base)
    topic = domain_ontology.preview_domain_ontology(store, **scope, model=model())
    editorial = store.semantic.preview_semantic_changes("tools", base, [change])
    return (
        store,
        {**scope, "proposal_id": topic["proposal_id"], "semantic_proposal_id": editorial["proposal_id"]},
        change,
    )


def test_concurrent_pair_and_retry_return_the_same_historical_editions(prepared):
    store, request, change = prepared
    apply = domain_tools(store)["apply_domain_ontology"]
    base = request["expected_revision"]
    alternate = store.semantic.preview_semantic_changes("tools", base, [{**change, "id": "other"}])
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: apply(**request), range(2)))
    assert {r["already_applied"] for r in results} == {False, True}
    assert {(r["analysis_revision"], r["domain_revision"], r["semantic_proposal_id"]) for r in results} == {
        (base + 1, base + 2, request["semantic_proposal_id"])
    }
    assert store.open_domain("tools")["domain"]["revision"] == base + 2
    with pytest.raises(ValueError, match="together"):
        apply(**{**request, "semantic_proposal_id": alternate["proposal_id"]})
    later = store.semantic.preview_semantic_changes("tools", base + 2, [{**change, "id": "later"}])
    store.semantic.apply_semantic_changes("tools", base + 2, later["proposal_id"])
    assert apply(**request)["domain_revision"] == base + 2 and revision(store) == base + 3


def test_second_write_failure_and_stale_ontology_leave_both_available(prepared):
    store, request, change = prepared
    base = request["expected_revision"]
    apply = domain_tools(store)["apply_domain_ontology"]
    write = store.semantic._write_reviewed_changes

    def fail_after_both(*args):
        write(*args)
        raise RuntimeError("second write rolled back")

    with patch.object(store.semantic, "_write_reviewed_changes", side_effect=fail_after_both):
        with pytest.raises(RuntimeError, match="rolled back"):
            apply(**request)
    assert revision(store) == base and not any(
        i["kind"] == "glossary" for i in store.open_domain("tools")["items"]
    )
    with store._transaction() as conn:
        assert not conn.execute("SELECT 1 FROM ontology_analyses").fetchone()
        assert not conn.execute(
            "SELECT 1 FROM semantic_proposals WHERE applied_revision IS NOT NULL"
        ).fetchone()
    old = graph(documents()[0])
    same = domain_ontology.stage_source_ontology(store, "tools", "task-runtimes", base, old)
    domain_ontology.stage_source_ontology(
        store, "tools", "task-runtimes", base, {**old, "note": "New reading."}, same["stage_id"]
    )
    with pytest.raises(ValueError, match="changed after preview"):
        apply(**request)
    assert revision(store) == base


def test_separately_applied_or_foreign_proposal_cannot_be_paired(prepared):
    store, request, change = prepared
    apply = domain_tools(store)["apply_domain_ontology"]
    scope = {k: v for k, v in request.items() if k != "semantic_proposal_id"}
    with pytest.raises(ValueError, match="current revision"):
        apply(**{**scope, "semantic_proposal_id": "0" * 64})
    store.request_domain("elsewhere", "Another domain")
    other = store.open_domain("elsewhere")["domain"]["revision"]
    store.semantic._save_web_pages("elsewhere", other, documents())
    other = store.open_domain("elsewhere")["domain"]["revision"]
    foreign = store.semantic.preview_semantic_changes("elsewhere", other, [change])
    with pytest.raises(ValueError, match="current revision"):
        apply(**{**scope, "semantic_proposal_id": foreign["proposal_id"]})
    assert revision(store) == scope["expected_revision"]
    apply(**scope)
    with pytest.raises(ValueError, match="together"):
        apply(**request)


def test_pair_rejects_a_saved_editorial_diff_that_changed_after_review(prepared):
    store, request, _ = prepared
    with store._transaction(write=True) as conn:
        conn.execute("UPDATE semantic_proposals SET changes='[]' WHERE id=?", (request["semantic_proposal_id"],))
    with pytest.raises(ValueError, match="differ from their preview"):
        domain_tools(store)["apply_domain_ontology"](**request)
    assert revision(store) == request["expected_revision"]
    with store._transaction() as conn:
        assert not conn.execute("SELECT 1 FROM ontology_analyses").fetchone()


def test_noop_editorial_plan_has_a_paired_receipt_without_an_extra_revision(prepared):
    store, request, change = prepared
    store.semantic.apply_semantic_changes(
        "tools", request["expected_revision"], request["semantic_proposal_id"]
    )
    base = revision(store)
    scope = dict(domain_id="tools", topic_id="task-runtimes", expected_revision=base)
    topic = domain_ontology.preview_domain_ontology(store, **scope, model=model())
    noop = store.semantic.preview_semantic_changes("tools", base, [change])
    assert noop["changes"][0]["operation"] == "unchanged"
    request = dict(**scope, proposal_id=topic["proposal_id"], semantic_proposal_id=noop["proposal_id"])
    apply = domain_tools(store)["apply_domain_ontology"]
    assert apply(**request)["domain_revision"] == base + 1
    assert apply(**request)["already_applied"] and revision(store) == base + 1
