from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader
from report_navigation import flat_outline
from test_domain_ontology import apply, create_domain, document, documents, revision, stage

from test_domain_report import approved_fixture

from knowledge_catalog.domain_report import build_domain_report, report_snapshot
from knowledge_catalog.domain_source_vocabulary import source_vocabulary
from knowledge_catalog.domains import DomainStore


def test_report_distinguishes_aliases_of_one_captured_passage_from_other_readings(tmp_path):
    store = DomainStore(tmp_path / "alias.sqlite3")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    store.semantic._save_web_pages("tools", revision(store), [document("alpha-mirror", "Replacement content.")])
    snapshot = report_snapshot(store, "tools")
    bundle = snapshot["ontology_models"]["task-runtimes"]
    graph = next(s for s in bundle["sources"] if s["source_id"] == "alpha-mirror")
    edge, = bundle["model"]["relations"]
    edge["evidence"].append({**edge["evidence"][0], "source_id": graph["source_id"]})

    def section(pdf, name):
        titles = list(flat_outline(pdf))
        index = next(i for i, d in enumerate(titles) if d.title == name)
        start = pdf.get_destination_page_number(titles[index])
        end = pdf.get_destination_page_number(titles[index + 1])
        return " ".join(" ".join(p.extract_text().split()) for p in pdf.pages[start:end+1])

    reader = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    assert "Ontology concepts" in {d.title for d in flat_outline(reader)}
    assert "Schema relationships" not in {d.title for d in flat_outline(reader)}
    doc = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    definitions = section(doc, "Concept definitions and alignments")
    relations = section(doc, "Schema relationships")
    assert "Worker · equivalent · Source 01 · Source 02 · Same captured passage" in definitions
    assert "Worker · equivalent · Source 03" in definitions
    assert "Source 01 · p1 · Archived text" in relations
    assert "Source 02 · p1 · Same captured passage as Source 01" in relations

    # Distinct quoted spans and distinct editorial decisions at the same locator retain their own readings.
    graph["relations"][0]["quote"] = "The worker executes tasks remotely."
    for mapping in bundle["model"]["mappings"]:
        if mapping["source_id"] == graph["source_id"]:
            mapping["rationale"] = "The local definition explicitly names the local execution role."
    doc = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    assert "Same captured passage" not in section(doc, "Schema relationships")
    assert "Same captured passage" not in section(doc, "Concept definitions and alignments")


def test_source_index_keeps_shared_local_ids_scoped_and_pins_each_directed_edge(tmp_path):
    store = DomainStore(tmp_path / "local.sqlite3")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    for topic in ("deployment", "scheduling"):
        stage(store, topic)
        apply(store, topic)
    store.semantic._save_web_pages("tools", revision(store), [document("alpha-mirror", "Replacement content.")])
    snapshot = report_snapshot(store, "tools")
    # Exercise a historical import with narrower mappings for two source aliases.
    for key, bundle in snapshot["ontology_models"].items():
        for mapping in bundle["model"]["mappings"]:
            if mapping["source_id"].startswith("alpha") and mapping["local_id"] == "worker":
                mapping["match"] = "narrower"
        # An observation may have its own narrower span in the same archived paragraph.
        mirror = next(s for s in bundle["sources"] if s["source_id"] == "alpha-mirror")
        mirror["observations"][0].update(state="conditional", qualifier="Only for the configured worker.",
                                         quote="The worker executes tasks remotely.")
        with store._transaction() as conn:
            directory = source_vocabulary(bundle, conn)
        snapshot["source_vocabularies"][key] = directory
        assert [g["source_id"] for g in directory["groups"]] == ["alpha-mirror", "alpha-reference"]
        for group in directory["groups"]:
            term, = group["terms"]
            edge, = group["edges"]
            passage, = group["passages"]
            assert term["id"] == "worker" and term["edges"] == [1]
            assert term["passage"] == edge["passage"] == (1, 1)
            assert (edge["subject"], edge["predicate"], edge["object"]) == ("Worker", "executes", "Task")
            status = "historical_verified" if group["source_id"] == "alpha-mirror" else "current"
            assert passage["quotes"] == {passage["text"]: status}
            obs, = term["observations"]
            assert obs["citation_status"] == status
            assert obs["passage"] == (None if group["source_id"] == "alpha-mirror" else (1, 1))
    doc = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    text = "".join(p.extract_text() for p in doc.pages)
    assert "Source vocabulary index" not in text and "Specimen observation ·" not in text
    review = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    detailed = " ".join(" ".join(p.extract_text().split()) for p in review.pages)
    assert detailed.count("Worker → executes → Task") >= 4 and "Archived capture." in detailed
    assert detailed.count("Specimen observation · Alpha · Conditional") == 2
    assert detailed.count("Specimen observation · Alpha · Present") == 2
    assert detailed.count("Only for the configured worker.") == 2
    assert detailed.count("p1 · Quoted text · “The worker executes tasks remotely.”") == 2
    assert "Observation evidence 1.S02.P1.1 · p1" in detailed
    outlines = [(d.title, review.get_destination_page_number(d)) for d in flat_outline(review)]
    indexes = [n for title, n in outlines if title == "Source vocabulary index"]
    assert len(indexes) == 2
    for i, n in enumerate(indexes, 1):
        page = review.pages[n]
        assert f"Worker · {i}.S" in page.extract_text()
        entry_links = [a.get_object() for a in page.get("/Annots", []) if "/Dest" in a.get_object()]
        assert len({tuple(link["/Dest"]) for link in entry_links}) >= 2
    broken = deepcopy(snapshot)
    broken["source_vocabularies"]["deployment"]["groups"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="document version"):
        build_domain_report(approved_fixture(broken))
    assert not source_vocabulary({"domain_id":"neighbor", "topic_id":"deployment", "model":{"mappings":[]},
                                  "sources":[]})["groups"]
