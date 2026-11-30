from io import BytesIO

from pypdf import PdfReader
from report_navigation import flat_outline
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from test_content_approval import approve
from test_domain_ontology import create_domain, documents, model, revision, stage

from test_domain_report import approved_fixture

from knowledge_catalog.domain_ontology import apply_domain_ontology, preview_domain_ontology
from knowledge_catalog.domain_report import _CitationTable, build_domain_report, export_report, report_snapshot
from knowledge_catalog.domain_report_hierarchy import build_report_hierarchy
from knowledge_catalog.domains import DomainStore


def test_relationship_rows_stay_together_unless_taller_than_a_page():
    style = getSampleStyleSheet()["BodyText"]

    def pages(citation_count):
        stream = BytesIO()
        doc = SimpleDocTemplate(stream, pagesize=(420, 310), topMargin=15, bottomMargin=15)
        citations = "<br/>".join(f"Passage {i:03d}" for i in range(citation_count))
        rows = [["From", "Predicate", "To", "Evidence"],
                [Paragraph("Instruction", style), Paragraph("guides", style), Paragraph("Agent", style), Paragraph(citations, style)]]
        table = _CitationTable(rows, colWidths=[75, 48, 45, 86], repeatRows=1)
        doc.build([Paragraph("Review", style), Spacer(1, 184), table])
        return [p.extract_text() for p in PdfReader(stream).pages]

    first, second = pages(5)
    assert "Passage" not in first and all(x in second for x in ("Instruction", "guides", "Agent", "Passage 004"))
    large = pages(63)
    assert len(large) > 3
    assert all(" ".join(large).count(f"Passage {i:03d}") == 1 for i in range(63))


def test_report_shows_scoped_cases_and_links_to_source_and_definition(tmp_path):
    store = DomainStore(tmp_path / "report.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    scope = store, "tools", "task-runtimes", revision(store)
    case = {
        "id": "alpha-worker",
        "subject_id": "alpha",
        "concept_id": "worker",
        "expected": "present",
        "scope": {"source_id": "alpha-reference"},
    }
    proposed = preview_domain_ontology(
        *scope,
        {
            **model(),
            "specimen_cases": [
                case,
                {
                    "id": "gamma-unknown",
                    "subject_id": "gamma",
                    "concept_id": "worker",
                    "expected": "unknown",
                },
            ],
        },
    )
    apply_domain_ontology(*scope, proposed["proposal_id"])
    approve(store, "tools", revision(store), baseline=True)
    snapshot = report_snapshot(store, "tools")
    default_bytes, default_file = export_report(store, "tools", revision(store))
    review_bytes, review_file = export_report(store, "tools", revision(store), format="pdf_with_specimens")
    assert default_bytes == build_domain_report(approved_fixture(snapshot))
    assert review_bytes == build_domain_report(approved_fixture(snapshot), include_specimens=True)
    assert default_file["filename"] == f"tools-r{revision(store)}-report.pdf"
    assert review_file["filename"] == f"tools-r{revision(store)}-specimen-review.pdf"
    default = PdfReader(BytesIO(default_bytes))
    overview = {entry.title: default.get_destination_page_number(entry) for entry in flat_outline(default)}
    assert overview["Domain context"] == 0
    assert overview["Glossary"] <= overview["Specimen validation"] <= overview["Sources"]
    assert not {"Evidence by subject", "Source register", "Source-local ontologies"} & overview.keys()
    extracted = " ".join(" ".join(page.extract_text().split()) for page in default.pages)
    assert "2 passed" in extracted and "Open Specimen checks" in extracted
    assert "No test case was defined for this specimen." in extracted
    assert "Which guide defines a worker?" in extracted and "Pending source review" in extracted
    assert overview["Validation questions"] >= overview["Sources"]
    assert "Gamma Worker Unknown Unknown" not in extracted
    assert "Unknown for all subjects" not in extracted
    pdf = PdfReader(BytesIO(review_bytes))
    sections = {entry.title: pdf.get_destination_page_number(entry) for entry in flat_outline(pdf)}
    assert (
        sections["Evidence by subject"] < sections["Specimen validation"] < sections["Category definitions"]
    )
    page = pdf.pages[sections["Specimen validation"]]
    text = " ".join(page.extract_text().split())
    assert all(
        label in text
        for label in (
            "2 passed",
            "2 of 3 specimens",
            "1 of 4 concepts",
            "Expected",
            "Observed",
            "Alpha Worker Present Present",
            "Gamma Worker Unknown Unknown",
        )
    )
    links = [entry.get_object() for entry in page["/Annots"]]
    assert any(entry.get("/A", {}).get("/URI") == documents()[0]["url"] for entry in links)
    assert any("/Dest" in entry for entry in links)
    target_id = page.indirect_reference.idnum
    domain_map = pdf.pages[sections["Domain map"]]
    assert sections["Domain context"] == 0 < sections["Ontology schema"] < sections["Domain map"]
    assert domain_map.indirect_reference.idnum in {
        a.get_object()["/Dest"][0].idnum for a in pdf.pages[sections["Ontology schema"]]["/Annots"] if "/Dest" in a.get_object()
    }
    assert any(
        entry.get_object().get("/Dest", [None])[0].idnum == target_id
        for entry in domain_map["/Annots"]
        if "/Dest" in entry.get_object()
    )
    legacy = snapshot["ontology_models"]["task-runtimes"]["model"]
    del legacy["specimen_cases"]
    previous = build_domain_report(approved_fixture(snapshot))
    legacy["specimen_cases"] = []
    assert previous == build_domain_report(approved_fixture(snapshot))
    assert all(entry.title != "Specimen validation" for entry in flat_outline(PdfReader(BytesIO(previous))))


def test_schema_pages_exclude_focused_specimen_and_scoped_relationship(tmp_path):
    store = DomainStore(tmp_path / "report.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    scope = store, "tools", "task-runtimes", revision(store)
    candidate = model()
    next(c for c in candidate["concepts"] if c["id"] == "router")["label"] = "Alpha router"
    review = candidate["schema_review"]
    next(c for c in review["concepts"] if c["id"] == "router")["role"] = "specimen"
    review["relations"][0]["role"] = "observation"
    candidate["map_focus"] = ["router", "worker"]
    candidate["report_groups"] = [
        dict(id="routers", label="Alpha equipment", definition="Specific equipment.", concepts=["router"]),
        dict(id="execution", label="Execution", definition="Task execution.", concepts=["worker", "task"]),
    ]
    proposal = preview_domain_ontology(*scope, candidate)
    apply_domain_ontology(*scope, proposal["proposal_id"])
    snapshot = report_snapshot(store, "tools")
    topic = build_report_hierarchy(snapshot)["topics"][0]
    assert topic["schema_node_ids"] == {"worker", "task", "gateway"}
    assert topic["schema_edge_keys"] == set()
    assert [c["id"] for c in topic["instance_records"]] == ["router"]
    default = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    default_sections = {entry.title for entry in flat_outline(default)}
    assert "Orphan concepts" in default_sections
    assert not {"Specimen vocabulary and scoped observations", "Specimen and scoped relationships"} & default_sections
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    pages = [" ".join(page.extract_text().split()) for page in pdf.pages]
    sections = {entry.title: pdf.get_destination_page_number(entry) for entry in flat_outline(pdf)}
    assert sections["Domain context"] == 0 < sections["Graph omissions"]
    omissions_page = pages[sections["Graph omissions"]]
    assert "3 concepts omitted." in omissions_page and "Graph omissions" in omissions_page
    assert "Ontology schema" not in sections
    opening = " ".join(pages[: sections["Evidence by subject"]])
    assert "Worker" in opening
    assert all(label not in opening for label in ("Alpha", "Beta", "Gamma", "executes"))
    assert "Alpha router" in pages[sections["Specimen vocabulary and scoped observations"]]
    assert "executes" in pages[sections["Specimen and scoped relationships"]]
    assert "Schema term index" not in sections
    index = sections["Graph omissions"]
    assert all(label in pages[index] for label in ("Gateway","Task","Worker"))
    destinations = [
        ann.get_object()["/Dest"] for ann in pdf.pages[index]["/Annots"] if "/Dest" in ann.get_object()
    ]
    assert len(destinations) == 3
    assert len({tuple(str(x) for x in dest) for dest in destinations}) == 3
    assert all(
        dest[0].idnum in {p.indirect_reference.idnum for p in pdf.pages[sections["Category definitions"] :]}
        for dest in destinations
    )
