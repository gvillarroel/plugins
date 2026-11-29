import json
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
from test_domain_ontology import apply, create_domain, document, documents, revision, stage

from knowledge_catalog.domain_ontology import stage_source_ontology
from knowledge_catalog.domain_ontology_bundle import build_ontology_bundle, export_ontology_bundle
from knowledge_catalog.domains import DomainStore


@pytest.fixture
def reviewed(tmp_path):
    store = DomainStore(tmp_path / "domains.sqlite3")
    create_domain(store)
    misc = [document("notes", "Unmodeled notes."), document("excluded", "Unrelated source.")]
    originals = documents()
    store.semantic._save_web_pages("tools", revision(store), originals + misc)
    stage(store)
    for doc, status in zip(misc, ("no_evidence", "out_of_scope")):
        stage_source_ontology(store, "tools", "task-runtimes", revision(store), {
            "source_id": doc["id"], "sha256": doc["sha256"], "status": status, "note": "Disposition reviewed."
        })
    reviewed_revision = apply(store)["analysis_revision"]
    other = store.request_domain("elsewhere", "Elsewhere")
    store.semantic._save_web_pages("elsewhere", other["domain"]["revision"], [originals[0], document("foreign", "Elsewhere only.")])
    return store, reviewed_revision


def test_explicit_export_pins_historical_documents_and_keeps_mirrored_assignments(reviewed):
    store, analysis_rev = reviewed
    store.semantic._save_web_pages("tools", revision(store), [document("alpha-reference", "Recrawled replacement.")])
    args = (store, "tools", "task-runtimes", revision(store))
    ordinary = build_ontology_bundle(*args)
    assert ordinary == build_ontology_bundle(*args, include_documents=False)
    full, receipt = export_ontology_bundle(*args, include_documents=True)
    assert receipt["includes_documents"] is True and receipt["analysis_revision"] == analysis_rev < receipt["revision"]
    assert receipt["filename"].endswith("-ontologies-with-documents.zip") and receipt["size_bytes"] == len(full)
    with ZipFile(BytesIO(ordinary)) as base, ZipFile(BytesIO(full)) as enhanced:
        assert set(enhanced.namelist()) - set(base.namelist()) == {"captured-documents.json"}
        assert all(base.read(name) == enhanced.read(name) for name in base.namelist() if name != "README.md")
        assert b"complete saved passages" in enhanced.read("README.md")
        docs = json.loads(enhanced.read("captured-documents.json"))
    by_id = {row["source_id"]: row for row in docs}
    assert len(docs) == len(by_id) == 4
    assert by_id.keys() == {"alpha-reference", "alpha-mirror", "beta-reference", "notes"}
    assert all(row["domain_id"] == "tools" for row in docs)
    assert by_id["alpha-reference"]["passages"] == by_id["alpha-mirror"]["passages"] == documents()[0]["passages"]
    for row in docs:
        assert sha256("\n\n".join(p["text"] for p in row["passages"]).encode()).hexdigest() == row["sha256"]
    assert full == build_ontology_bundle(*args, include_documents=True)
    with pytest.raises(ValueError, match="revision"):
        build_ontology_bundle(store, "tools", "task-runtimes", analysis_rev, include_documents=True)
    with pytest.raises(ValueError, match="ontology"):
        build_ontology_bundle(store, "elsewhere", "task-runtimes", store.open_domain("elsewhere")["domain"]["revision"], True)


@pytest.mark.parametrize("damage", ["missing", "digest", "duplicate_locator"])
def test_unusable_pinned_capture_fails_closed_even_if_another_domain_has_the_content(reviewed, damage):
    store, rev = reviewed
    with store._transaction(write=True) as conn:
        if damage == "missing":
            conn.execute("DELETE FROM domain_documents WHERE domain_id='tools' AND source_id='alpha-reference'")
        else:
            rows = [{"locator":"p1","text":"Corrupt or recrawled content."}]
            if damage == "duplicate_locator":
                rows.append(rows[0])
            conn.execute("UPDATE domain_documents SET passages=?, passage_count=? WHERE domain_id='tools' AND source_id='alpha-reference'",
                         (json.dumps(rows), len(rows)))
    with pytest.raises(ValueError, match="tools/alpha-reference"):
        build_ontology_bundle(store, "tools", "task-runtimes", rev, include_documents=True)
