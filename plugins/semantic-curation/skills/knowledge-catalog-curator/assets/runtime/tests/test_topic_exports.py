import argparse
import csv
import json
from io import BytesIO, StringIO
from zipfile import ZipFile

import pytest
from pypdf import PdfReader
from report_navigation import flat_outline
from pyshacl import validate
from rdflib import RDF, Graph, Namespace
from test_domain_google_import import PROJECT, REGION, Cloud, confirmed
from test_domain_ontology import apply, create_domain, document, documents, revision, stage

from test_domain_report import approved_fixture

from knowledge_catalog import domain_cli, domain_provider
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_query import domain_ontology_from_source
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domain_ontology import read_domain_ontology
from knowledge_catalog.domain_ontology_bundle import build_ontology_bundle
from knowledge_catalog.domain_report import build_domain_report, report_snapshot
from knowledge_catalog.domain_report_hierarchy import build_report_hierarchy
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow


@pytest.fixture
def catalog(tmp_path):
    store = DomainStore(tmp_path / "domains.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    return store


@pytest.mark.parametrize("include_documents", [False, True])
def test_export_checks_each_saved_citation_and_lists_source_dispositions(catalog, include_documents):
    topic, rev = "task-runtimes", revision(catalog)
    def build():
        return build_ontology_bundle(catalog, "tools", topic, rev, include_documents)
    with ZipFile(BytesIO(build())) as archive:
        coverage = json.loads(archive.read("source-coverage.json"))
        assert (coverage["domain_id"], coverage["topic_id"], coverage["domain_revision"]) == ("tools", topic, rev)
        rows = {r["source_id"]: r for r in coverage["sources"]}
        assert len(rows) == 4 and rows["private-manual"]["cited_passage_count"] is None
        entry = rows["alpha-reference"]
        assert entry["cited_passage_count"] == entry["passage_count"] == 1
        assert entry["citations_by_kind"] == {"concepts": 2, "observations": 1, "relations": 1}
        assert ("captured-documents.json" in archive.namelist()) == include_documents
    with catalog._transaction(write=True) as conn:
        raw = conn.execute("SELECT bundle FROM ontology_analyses WHERE domain_id=? AND topic_id=?", ("tools", topic)).fetchone()[0]
        study = json.loads(raw)
        graph = next(s for s in study["sources"] if s["source_id"] == "alpha-reference")
        graph["relations"][0]["quote"] = "This sentence is missing from the cited passage."
        conn.execute("UPDATE ontology_analyses SET bundle=? WHERE domain_id=? AND topic_id=?",
                     (json.dumps(study), "tools", topic))
    with pytest.raises(ValueError, match="verbatim"):
        build()


def test_export_qualified_assertions_and_domain_first_pdf(catalog):
    rev = revision(catalog)
    raw = build_ontology_bundle(catalog, "tools", "task-runtimes", rev)
    assert raw == build_ontology_bundle(catalog, "tools", "task-runtimes", rev)
    with ZipFile(BytesIO(raw)) as z:
        assert len([name for name in z.namelist() if name.startswith("sources/")]) == 4
        validation = json.loads(z.read("validation.json"))
        assert validation["shacl"] == "conformant" and validation["changed_sources_since_analysis"] == []
        vocab = Namespace("urn:knowledge-catalog:vocabulary:")
        for source in json.loads(z.read("analysis.json"))["sources"]:
            native = Graph().parse(data=z.read(f"source-rdf/{source['source_id']}.ttl"), format="turtle")
            source_nodes = set(native.subjects(RDF.type, vocab.SourceOntology))
            assert len(source_nodes) == 1 and next(iter(source_nodes)).endswith(":" + source["source_id"])
            assert set(native.objects(None, vocab.source)) <= source_nodes
            assert len(set(native.subjects(RDF.type, vocab.LocalConcept))) == len(source["concepts"])
            assert len(set(native.subjects(RDF.type, vocab.LocalRelation))) == len(source["relations"])
            assert not list(native.subjects(RDF.type, vocab.Alignment))
        states = {
            (r["concept_id"], r["subject_id"]): r["state"]
            for r in csv.DictReader(StringIO(z.read("subject-comparison.csv").decode()))
        }
        assert [states["worker", k] for k in ("alpha", "beta", "gamma")] == ["present", "absent", "unknown"]
        assert states["gateway", "beta"] == "unknown"
        # A malformed observation must fail for its missing exact quotation.
        data = Graph().parse(data=z.read("data.ttl"), format="turtle")
        data.parse(data=z.read("ontology.ttl"), format="turtle")
        observation = next(data.subjects(RDF.type, vocab.Observation))
        data.remove((observation, vocab.quote, None))
        ok, _, diagnostic = validate(
            data, shacl_graph=Graph().parse(data=z.read("shapes.ttl"), format="turtle")
        )
        assert not ok and "quote" in diagnostic
    snapshot = report_snapshot(catalog, "tools", rev)
    snapshot["ontology_models"]["task-runtimes"]["model"]["report_groups"] = [
        {"id": "execution", "label": "Execution", "definition": "How work reaches an agent.",
         "concepts": ["worker", "task"]},
        {"id": "routing", "label": "Routing", "definition": "How model requests travel.",
         "concepts": ["router", "gateway"]},
    ]
    hierarchy = build_report_hierarchy(snapshot)
    topic, = hierarchy["topics"]
    assert topic["id"] == "task-runtimes"
    for (concept, subject), expected in states.items():
        assert topic["nodes"][concept]["subjects"].get(subject, "unknown") == expected
    edge, = topic["relations"]
    assert (edge["from_id"], edge["predicate"], edge["to_id"]) == ("worker", "executes", "task")
    assert edge["evidence"][0]["quote"] == documents()[0]["text"]
    reader = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    page_by_section = {entry.title: reader.get_destination_page_number(entry) for entry in flat_outline(reader)}
    assert page_by_section["Domain context"] == 0
    assert page_by_section["Domain context"] < page_by_section["Ontology schema"] < page_by_section["Domain map"] < page_by_section["Ontology concepts"]
    assert not {"Evidence by subject", "Source register", "Schema relationships"} & page_by_section.keys()
    graph = reader.pages[page_by_section["Ontology schema"]]
    targets = [link.get_object()["/Dest"][0].idnum for link in graph["/Annots"] if "/Dest" in link.get_object()]
    definitions = reader.pages[page_by_section["Ontology concepts"]]
    assert definitions.indirect_reference.idnum in targets and "The worker executes the task." in definitions.extract_text()
    assert any(link.get_object().get("/A", {}).get("/URI") == documents()[0]["url"]
               for link in definitions["/Annots"])
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    pages = [" ".join(page.extract_text().split()) for page in pdf.pages]
    assert pdf.outline[0].title == "Domain context" and "Task runtimes in the assigned product guides." in pages[0]
    sections = {entry.title: pdf.get_destination_page_number(entry) for entry in flat_outline(pdf)}
    graph_page, map_page = sections["Ontology schema"], sections["Domain map"]
    assert 0 < graph_page < map_page
    first = pages[graph_page]
    assert all(w in first for w in ("Worker", "Task", "executes"))
    assert "Domain map" in pages[map_page] and "Execution" in pages[map_page]
    assert "Graph omissions" in pages[map_page] and "Gateway" in pages[map_page]
    assert "How work reaches an agent." not in first
    assert "Canonical worker." not in first and "The definition has the same scope." not in first
    assert "Open ontology schema" in pages[map_page]
    assert "Gateway" not in first
    graph_destinations = {
        annot.get_object()["/Dest"][0].idnum for annot in pdf.pages[graph_page].get("/Annots", [])
    }
    register = next(i for i, content in enumerate(pages) if "Schema relationships" in content)
    assert pdf.pages[register].indirect_reference.idnum in graph_destinations
    text = " ".join(pages)
    assert all(label in text for label in ("Worker", "Task", "executes", "Alpha", "Beta", "Gamma"))
    assert text.index("Ontology schema") < text.index("Domain map") < text.index("Canonical worker.")
    assert text.index("Evidence by subject") < text.index("Canonical worker.")
    assert text.index("Category definitions") < text.index("How work reaches an agent.") < text.index("Canonical worker.")
    assert "How model requests travel." in text
    evidence = next(page for page in pages if "Evidence by subject" in page)
    assert "Worker" in evidence
    assert all(label in evidence for label in ("Alpha Present", "Beta Absent", "Gamma Unknown"))
    assert "Source register" in text
    assert all("feature" not in entry.title.lower() for entry in flat_outline(pdf))


def test_google_topic_roundtrip_keeps_old_document_and_rejects_stripped_receipt(catalog, tmp_path, monkeypatch):
    topic = "task-runtimes"
    initial = revision(catalog)
    catalog.semantic._save_web_pages("tools", initial, [document("beta-reference", "Updated content.")])
    catalog.domain_action("tools", "review", revision(catalog))
    catalog.domain_action("tools", "publish", revision(catalog))
    Workflow(catalog.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )
    cloud = Cloud()
    receipt = import_google(catalog, "tools", PROJECT, REGION, session=cloud, **confirmed(catalog, "tools"))
    assert receipt["counts"]["ontologies"] > 4
    fresh = DomainStore(tmp_path / "restored" / "domains.sqlite3")
    with pytest.raises(CatalogError):
        restore_google(
            fresh,
            {**receipt, "counts": {k: v for k, v in receipt["counts"].items() if k != "ontologies"}},
            session=cloud,
        )
    restore_google(fresh, receipt, session=cloud)
    observation = read_domain_ontology(fresh, "tools", topic, "pattern", concept_id="worker")
    assert observation["stale"] and observation["analysis_revision"] == initial
    assert observation["cells"][1]["observations"][0]["quote"].startswith("Beta explicitly lacks")
    assert (
        fresh.published_domain("tools")["ontology_models"]
        == catalog.published_domain("tools")["ontology_models"]
    )
    monkeypatch.setattr(domain_provider, "google_session", lambda project: cloud)
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=fresh.path.parent)
    domain_cli.arguments(parser.add_subparsers())
    output = tmp_path / "cloud-ontology.zip"
    args = parser.parse_args(["domains", "ontology-export", "tools", topic, "--expected-revision", str(receipt["revision"]),
                              "--source", "google", "--output", str(output)])
    info = domain_cli.run(args)
    with ZipFile(output) as exported:
        assert info["source"] == "google" and "captured-documents.json" not in exported.namelist()
        assert json.loads(exported.read("google-snapshot.json"))["domain_id"] == "tools"


def test_ontology_export_reads_verified_google_revision_and_pinned_documents(catalog):
    Workflow(catalog.path.parent).configure(project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True)
    cloud = Cloud()
    receipt = import_google(catalog, "tools", PROJECT, REGION, session=cloud, **confirmed(catalog, "tools"))
    scope = ("tools", "task-runtimes", receipt["revision"])
    options = dict(source="google", session=cloud, include_documents=True)
    first, meta = domain_ontology_from_source(catalog, *scope, **options)
    assert meta["source"] == "google" and meta["google_snapshot"]["dataset"] == receipt["resource"]
    catalog.semantic._save_web_pages("tools", revision(catalog), [document("beta-reference", "A later workspace-only version.")])
    second, newer = domain_ontology_from_source(catalog, *scope, **options)
    assert first == second and newer["google_snapshot"]["newer_local_revision"]
    with ZipFile(BytesIO(second)) as archive:
        origin = json.loads(archive.read("google-snapshot.json"))
        captured = json.loads(archive.read("captured-documents.json"))
        assert (origin["project"], origin["location"], origin["domain_id"], origin["revision"]) == (PROJECT, REGION, "tools", scope[2])
        assert origin["row_sha256"] == receipt["row_sha256"]["editorial_content_v1"]
        assert "local_revision" not in origin and "newer_local_revision" not in origin
        assert all(row["domain_id"] == "tools" for row in captured)
        assert b"A later workspace-only version." not in archive.read("captured-documents.json")
        for doc in captured:
            assert archive.read(f"source-rdf/{doc['source_id']}.ttl")
    with pytest.raises(ValueError, match="source=google"):
        domain_ontology_from_source(catalog, *scope, receipt=receipt, source="workspace")
    with pytest.raises(ValueError):
        domain_ontology_from_source(catalog, *scope, receipt={**receipt, "domain_id": "other"}, **options)
    cloud.forbid_read = True
    with pytest.raises(CatalogError):
        domain_ontology_from_source(catalog, *scope, **options)
