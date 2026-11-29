from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate

from knowledge_catalog import domain_report_vocabulary as reader
from knowledge_catalog.domain_report import _register_fonts


def capture():
    evidence = dict(source_id="manual", sha256="e"*64, locator="Setup · 3", quote="Boats dock at the pier.")
    item = dict(domain_id="ports", kind="ontology", id="pier", title="Pier", description="A structure at a berth.", evidence=evidence)
    glossary = dict(item, kind="glossary", description="A place where a boat can dock.")
    source = dict(domain_id="ports", id="manual", title="Harbour manual", document={"sha256": evidence["sha256"]})
    return {"domain": {"id": "ports"}}, {"ontology": [item], "glossary": [glossary]}, {"manual": (1, source)}


def test_equivalence_and_examples_require_review_of_current_records_and_sources(monkeypatch):
    snapshot, groups, sources = capture()
    left, right = groups["ontology"][0], groups["glossary"][0]
    profile = {
        "ontology/pier": dict(record_sha256=reader._definition_digest(left), witness=left["evidence"], example="A launch docks at a pier.", same_meaning_as="glossary/pier"),
        "glossary/pier": dict(record_sha256=reader._definition_digest(right), witness=right["evidence"], example="A ferry docks at a pier."),
    }
    monkeypatch.setattr(reader, "_profile", lambda domain: profile if domain == "ports" else {})
    term, = reader.reader_entries(snapshot, groups, sources)
    assert term["item"]["kind"] == "glossary"
    assert term["members"][0]["review"]["example"] == "A launch docks at a pier."
    assert term["review"]["example"] == "A ferry docks at a pier."

    changed = deepcopy(groups)
    changed["glossary"][0]["description"] = "A vertical support in a building."
    rows = reader.reader_entries(snapshot, changed, sources)
    assert len(rows) == 2 and not next(r for r in rows if r["item"]["kind"]=="glossary")["review"]
    sources["manual"][1]["document"]["sha256"] = "d"*64
    assert all(not r["review"] and not r["citations"] for r in reader.reader_entries(snapshot, groups, sources))


def test_unchanged_words_cannot_merge_another_domains_concepts_or_display_its_examples():
    snapshot, groups, sources = capture()
    assert len(reader.reader_entries(snapshot, groups, sources)) == 2
    groups["ontology"][0]["domain_id"] = "elsewhere"
    with pytest.raises(ValueError, match="another domain"):
        reader.reader_entries(snapshot, groups, sources)


def test_example_cannot_borrow_another_records_passage_without_naming_and_pinning_that_record(monkeypatch):
    snapshot, groups, sources = capture()
    owner = groups["glossary"][0]
    term = groups["ontology"][0]
    term["evidence"] = {**term["evidence"], "quote": "A structure at the water's edge."}
    note = dict(record_sha256=reader._definition_digest(term), witness=owner["evidence"], example="A boat docks here.")
    monkeypatch.setattr(reader, "_profile", lambda domain: {"ontology/pier": note})

    def applied():
        return next(r["review"] for r in reader.reader_entries(snapshot, groups, sources) if r["item"]["kind"]=="ontology")

    assert not applied()
    note.update(witness_record="glossary/pier", witness_record_sha256=reader._definition_digest(owner))
    assert applied()["example"] == "A boat docks here."
    groups["glossary"].append({**owner, "id": "berth"})
    groups["glossary"][0]["evidence"] = {**owner["evidence"], "quote": "This passage was corrected."}
    assert not applied()

def test_compact_source_table_repeats_the_header_and_links_every_web_document():
    _register_fonts()
    sources = {str(i): (i, {"id": str(i), "title": f"Handbook {i}", "reference": f"https://example.org/guide/{i}"}) for i in range(1, 81)}
    sources["81"] = (81, {"id": "81", "title": "Manual field note", "reference": "javascript:void(0)"})
    stream = BytesIO()
    doc = SimpleDocTemplate(stream, pagesize=A4)
    story = []
    reader.draw_source_table(story, sources, doc.width-12)
    doc.build(story)
    pages = PdfReader(BytesIO(stream.getvalue())).pages
    assert len(pages) >= 2
    assert all("Document" in p.extract_text() and "Origin" in p.extract_text() for p in pages)
    assert "Manual field note" in pages[-1].extract_text()
    urls = [a.get_object().get("/A", {}).get("/URI") for p in pages for a in p.get("/Annots", [])]
    assert set(urls) == {f"https://example.org/guide/{i}" for i in range(1, 81)}


def test_manual_glossary_and_source_classes_without_passages_still_export():
    _register_fonts()
    snapshot, groups, _ = capture()
    groups["glossary"][0].pop("evidence")
    groups["ontology"][0].pop("evidence")
    groups["ontology"][0]["description"] = ""
    story = []
    reader.draw_reader_glossary(story, snapshot, groups, {}, {"pier":"class-0"}, {("glossary","pier"):"term-0"})
    stream = BytesIO()
    SimpleDocTemplate(stream, pagesize=A4).build(story)
    text = PdfReader(BytesIO(stream.getvalue())).pages[0].extract_text()
    assert "Glossary" in text and "A place where a boat can dock." in text and "Definition pending review." in text
    assert "Example." not in text and "Source wording" not in text
