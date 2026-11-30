"""Taxonomy movements in the reader delta use each side's recorded parent and captured passage."""

from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader
from test_content_approval import approve
from test_domain_semantics import page
from test_report_delta_graph import page_for

from knowledge_catalog.domain_report import build_domain_report, report_snapshot
from knowledge_catalog.domain_report_delta_taxonomy import taxonomy_changes
from knowledge_catalog.domains import DomainStore

OLD = "The prior classification places the test under Retrieval."
NEW = "The revised classification places the test under Reasoning."


def category(ident, parent=None, *, quote=OLD, title=None, **fields):
    row = dict(kind="taxonomy", id=ident, title=title or ident.capitalize(), description="An evaluation category.",
               source_id="web-control", locator="p1", quote=quote, subtype="Evaluation category")
    if parent:
        row.update(relation="broader", target_id=parent)
    return {**row, **fields}


def apply(store, rows):
    revision = store.open_domain("memory")["domain"]["revision"]
    proposal = store.semantic.preview_semantic_changes("memory", revision, rows)
    store.semantic.apply_semantic_changes("memory", revision, proposal["proposal_id"])


@pytest.fixture
def moved(tmp_path):
    store = DomainStore(tmp_path / "domain.db")
    store.request_domain("memory", "Memory evaluation", description="How researchers evaluate memory.")
    store.semantic._save_web_pages("memory", 1, [page(OLD)])
    apply(store, [category("retrieval"), category("reasoning"), category("test", "retrieval", title="Recall test"),
                  category("retired", "retrieval"), category("reworded", "retrieval")])
    approve(store, "memory", 3, baseline=True)
    store.semantic._save_web_pages("memory", 4, [page(NEW)])
    apply(store, [category("test", "reasoning", title="Updated recall test", quote=NEW),
                  category("fresh", "reasoning", quote=NEW),
                  category("retired", quote=NEW, relation=None, target_id=None),
                  category("reworded", "retrieval", quote=NEW, description="A clearer definition."),
                  category("specimen", "reasoning", quote=NEW, subtype="Research specimen"),
                  category("compare", "reasoning", quote=NEW, subtype="Comparison dimension"),
                  category("child-of-comparison", "compare", quote=NEW)])
    return store


def test_move_addition_and_deletion_use_linked_before_and_after(moved):
    snapshot = report_snapshot(moved, "memory", 6)
    links = taxonomy_changes(snapshot, snapshot["approval_delta"]["rows"])
    assert [(r["side"], r["parent"], r["child"]) for r in links] == [
        ("before", "Retrieval", "Recall test"), ("before", "Retrieval", "Retired"),
        ("after", "Reasoning", "Fresh"), ("after", "Reasoning", "Updated recall test")]
    pdf = PdfReader(BytesIO(build_domain_report(snapshot, approval_filter="pending_changes")))
    hierarchy = pdf.pages[page_for(pdf, "Taxonomy changes")]
    assert page_for(pdf, "Domain context") < page_for(pdf, "Taxonomy changes") < page_for(pdf, "Change details")
    text = hierarchy.extract_text()
    assert all(s in text for s in ("Previously approved", "If accepted", "Broader category", "Narrower category",
                                   "− T1 · Recall test", "+ T1 · Updated recall test", "− T2 · Retired", "+ T3 · Fresh"))
    assert all(s not in text for s in ("Reworded", "Specimen", "Comparison"))
    assert b"[4 3] 0 d" in hierarchy.get_contents().get_data()
    destinations = [a.get_object()["/Dest"][0].idnum for a in hierarchy["/Annots"]]
    for label in ("Updated recall test", "Retired", "Fresh"):
        target = pdf.pages[page_for(pdf, label)]
        assert destinations.count(target.indirect_reference.idnum) >= (2 if label == "Updated recall test" else 1)
        assert "Taxonomy change T" in target.extract_text()
    assert all("Pending definitions:" in p.extract_text() for p in pdf.pages)


def test_unrelated_edits_and_unverified_archives_supply_no_hierarchy(moved):
    snapshot = report_snapshot(moved, "memory", 6)
    rows = snapshot["approval_delta"]["rows"]
    reworded = next(r for r in rows if r["key"].endswith("/reworded"))
    assert taxonomy_changes(snapshot, [reworded]) == []
    move = next(r for r in rows if r["key"].endswith("/test"))
    deleted = {**next(r for r in rows if r["key"].endswith("/retired")), "change": "deleted", "after": None}
    assert [(r["side"], r["parent"]) for r in taxonomy_changes(snapshot, [deleted])] == [("before", "Retrieval")]
    bad = deepcopy(move)
    bad["after"]["attributes"]["target_id"] = "retrieval"
    assert taxonomy_changes(snapshot, [bad]) == []
    bad = deepcopy(move)
    bad["after"]["evidence"][0]["quote"] = "An unrelated passage."
    assert [r["side"] for r in taxonomy_changes(snapshot, [bad])] == ["before"]
    bad = deepcopy(move)
    bad["after"]["evidence"][0]["domain_id"] = "neighbor"
    assert [r["side"] for r in taxonomy_changes(snapshot, [bad])] == ["before"]
    unarchived = {k: v for k, v in snapshot.items() if k != "_approved_projection"}
    assert [r["side"] for r in taxonomy_changes(unarchived, [move])] == ["after"]
    foreign = deepcopy(snapshot)
    foreign["_taxonomy_change_witnesses"]["domain_id"] = "another"
    with pytest.raises(ValueError, match="domain or revision"):
        taxonomy_changes(foreign, rows)
    # Damage only the old capture in the fixture. The current capture and new parent remain independently provable.
    with moved._transaction(write=True) as conn:
        conn.execute("UPDATE domain_documents SET passages='[]' WHERE domain_id='memory' AND current=0")
    missing = report_snapshot(moved, "memory", 6)
    assert {r["side"] for r in taxonomy_changes(missing, missing["approval_delta"]["rows"])} == {"after"}


def test_many_siblings_keep_every_wbs_link_and_no_extra_root(tmp_path):
    store = DomainStore(tmp_path / "large.db")
    store.request_domain("memory", "Field study", description="Observed category relationships.")
    store.semantic._save_web_pages("memory", 1, [page(OLD)])
    apply(store, [category("retrieval"), *[category(f"ability-{i:02d}", "retrieval") for i in range(48)]])
    snapshot = report_snapshot(store, "memory", 3)
    pdf = PdfReader(BytesIO(build_domain_report(snapshot, approval_filter="pending_changes")))
    first, last = page_for(pdf, "Taxonomy changes"), page_for(pdf, "Change details")
    assert last > first + 1
    diagram_pages = list(pdf.pages[first:last])
    text = "\n".join(p.extract_text() for p in diagram_pages)
    assert text.count("Field study") == len(diagram_pages)  # The running title is the only domain label.
    destinations = {a.get_object()["/Dest"][0].idnum for p in diagram_pages for a in p.get("/Annots", [])}
    for i in range(48):
        label = f"Ability-{i:02d}"
        assert text.count(label) == 1
        assert pdf.pages[page_for(pdf, label)].indirect_reference.idnum in destinations
