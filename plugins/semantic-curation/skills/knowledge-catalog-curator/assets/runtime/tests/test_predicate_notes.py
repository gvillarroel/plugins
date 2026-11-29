import hashlib
import io
import json
from copy import deepcopy
from zipfile import ZipFile

import pytest
from pypdf import PdfReader
from rdflib import OWL, RDF, RDFS, Graph
from report_navigation import flat_outline
from test_domain_ontology import document

from knowledge_catalog import domain_ontology as ontology
from test_domain_report import approved_fixture

from knowledge_catalog.domain_ontology_bundle import build_ontology_bundle
from knowledge_catalog.domain_ontology_tools import ontology_tools
from knowledge_catalog.domain_predicate_notes import KC
from knowledge_catalog.domain_report import (
    _ReaderDefinitions,
    _register_fonts,
    build_domain_report,
    report_snapshot,
)
from knowledge_catalog.domain_report_connections import Connections, _signature
from knowledge_catalog.domain_report_examples import DefinitionExamples, _profiles
from knowledge_catalog.domain_report_hierarchy import build_report_hierarchy
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.schema_replay import validate_archive

TOPIC = "circulation"
SOURCE = "lending-rules"
LOAN = {"from_id": "branch", "predicate": "issues", "to_id": "loan"}
CARD = {"from_id": "branch", "predicate": "issues", "to_id": "card"}
BOOK = {"from_id": "branch", "predicate": "reserves", "to_id": "book"}
PASSAGES = ["A branch issues a loan.", "A branch issues a library card.", "A branch reserves a book."]


def test_reader_examples_use_only_reviewed_meanings_and_matching_passages():
    profile = _profiles()["harnesses", "harness-architecture"]
    row = profile["concepts"]["environment"]
    pin = row["witness"]
    native = {"id": pin["local_id"], "label": "Cloud environment", "definition": row["expected_definition"],
              "locator": pin["locator"], "quote": pin["quote"]}
    source = {"source_id": pin["source_id"], "sha256": pin["sha256"], "status": "analyzed",
              "title": "Cloud environments", "observations": [], "concepts": [native], "relations": []}
    mapping = {"source_id": pin["source_id"], "local_id": native["id"], "canonical_id": "environment",
               "match": "exact", "rationale": "Aligned to execution settings."}
    bundle = {"domain_id": "harnesses", "topic_id": "harness-architecture", "sources": [source],
              "subjects": [], "model": {"mappings": [mapping]}}
    concept = {"id": "environment", "definition": row["expected_definition"]}
    topic = {"nodes": {"environment": concept}, "relations": [], "schema_edge_keys": set(),
             "schema_node_ids": {"environment"}}
    category = dict(id="execution", label="Execution", definition=profile["categories"]["execution"]["expected_definition"])

    def read():
        return DefinitionExamples(bundle, topic)

    assert read().descriptions["environment"][0].startswith("The computing resources")
    assert read().example("environment")["text"] == pin["quote"]
    assert read().category_question(category).startswith("Where do project commands")
    assert not read().category_question({**category, "definition": "A new category."})
    bundle["domain_id"] = "another-domain"
    assert not read().descriptions and not read().category_question(category)
    bundle["domain_id"] = "harnesses"
    bundle["topic_id"] = "other-topic"
    assert not read().descriptions
    bundle["topic_id"] = "harness-architecture"
    for item, field in [(source, "sha256"), (native, "locator"), (native, "quote"), (concept, "definition")]:
        original = item[field]
        item[field] = "0" * 64
        assert not read().descriptions
        item[field] = original
    mapping["match"] = "related"
    assert not read().descriptions and read().example("environment")["related"]
    native["domain_id"] = "another-domain"
    assert read().example("environment") is None

    category.update(nodes=[concept], relations=[])
    case = profile["categories"]["execution"]["example"]
    pin = case["witness"]
    native.pop("domain_id")
    native.update(id=pin["local_id"], quote=pin["quote"], locator=pin["locator"])
    source.update(source_id=pin["source_id"], sha256=pin["sha256"])
    mapping.update(local_id=pin["local_id"], source_id=pin["source_id"], match="exact")
    assert read().category_example(category)["text"] == case["text"]
    assert read().category_example({**category, "nodes": []}) is None
    native["quote"] = "A new passage about deployment."
    assert read().category_example(category)["text"] == native["quote"]
    # A document may discuss more products than its observation rows cover.
    source["observations"] = [{"subject_id": "desktop"}]
    bundle["subjects"] = [{"id": "desktop", "label": "ChatGPT Desktop"}]
    _register_fonts()
    reader = _ReaderDefinitions(bundle, topic, {})
    scenario = {**pin, "text": "Codex sends a request.", "verbatim": False}
    assert reader.illustration(scenario)[0].getPlainText().startswith("Example · Codex sends a request.")


def seed(store, domain):
    store.request_domain(domain, domain.title())
    doc = document(SOURCE, " ".join(PASSAGES))
    store.semantic._save_web_pages(domain, 1, [doc])
    concepts = [
        dict(id=key, label=key.title(), definition=meaning)
        for key, meaning in [
            ("branch", "A library service location."),
            ("card", "A credential for a patron."),
            ("loan", "A recorded act of lending."),
            ("book", "A work available for lending."),
        ]
    ]
    edges = [LOAN, CARD, BOOK]
    citations = [dict(locator="p1", quote=quote) for quote in PASSAGES]
    graph = dict(
        source_id=SOURCE,
        sha256=doc["sha256"],
        status="analyzed",
        note="Library lending policy.",
        concepts=[{**c, "locator": "p1", "quote": doc["text"]} for c in concepts],
        relations=[{**e, **cite} for e, cite in zip(edges, citations)],
    )
    revision = store.open_domain(domain)["domain"]["revision"]
    ontology.stage_source_ontology(store, domain, TOPIC, revision, graph)
    model = dict(
        title="Library lending",
        scope="Lending transactions.",
        questions=["What does a branch issue?"],
        concepts=concepts,
        relations=[{**e, "evidence": [{**e, "source_id": SOURCE}]} for e in edges],
        mappings=[
            dict(
                source_id=SOURCE,
                local_id=c["id"],
                canonical_id=c["id"],
                match="exact",
                rationale="The lending guide uses this term in this sense.",
            )
            for c in concepts
        ],
        schema_review=dict(
            concepts=[
                {"id": c["id"], "role": "schema", "reason": "Reusable lending role."} for c in concepts
            ],
            relations=[{**e, "role": "schema", "reason": "Reusable lending relationship."} for e in edges],
        ),
    )
    revision = apply(store, domain, revision, model)

    def example(edge, index):
        return {
            **edge,
            "interpretation": PASSAGES[index],
            "witness": {**edge, "source_id": SOURCE, "sha256": doc["sha256"], **citations[index]},
        }

    registry = dict(
        domain_id=domain,
        topic_id=TOPIC,
        reviewed_at_revision=revision + 1,
        definitions=[
            dict(
                predicate="issues",
                label="Issues",
                definition="The library formally creates or grants a record.",
                forward_reading="A branch issues a record.",
                reverse_reading="A record is issued by a branch.",
                subject_role="Library branch",
                object_role="Issued record",
                modality="Documented service",
                scope="Applies to the lending policy of this library.",
                examples=[example(LOAN, 0)],
                counterexamples=[example(BOOK, 2)],
            )
        ],
    )
    return model, registry, revision


def apply(store, domain, revision, model):
    preview = ontology.preview_domain_ontology(store, domain, TOPIC, revision, model)
    return ontology.apply_domain_ontology(store, domain, TOPIC, revision, preview["proposal_id"])[
        "analysis_revision"
    ]


def lookup(store, domain, revision, edge):
    reader = ontology_tools(store)[-1]
    return reader(domain_id=domain, topic_id=TOPIC, view="relation_meaning", revision=revision, **edge)


def test_alignment_batch_pins_header_witnesses(library):
    store, model, registry, current = library
    args = store, "library", TOPIC, current
    header = {k: v for k, v in model.items() if k not in ("concepts", "mappings", "relations")}
    header["predicate_registry"] = registry
    ontology.stage_ontology_alignment(*args, "meaning", {"header": header})
    content = {k: model[k] for k in ("concepts", "mappings", "relations")}
    ontology.stage_ontology_alignment(*args, "terms", content)
    preview = ontology.preview_domain_ontology(*args)
    assert preview["schema_validation"]["status"] == "passed"
    with store._transaction() as conn:
        result = conn.execute(
            "SELECT pins FROM ontology_alignment_parts WHERE domain_id=? AND topic_id=? AND part_id=?",
            ("library", TOPIC, "meaning"),
        ).fetchone()
    assert set(json.loads(result["pins"])) == {SOURCE}
    bad = deepcopy(header)
    bad["predicate_registry"]["definitions"][0]["counterexamples"][0]["witness"]["source_id"] = "unassigned"
    with pytest.raises(ValueError, match="referenced source graphs"):
        ontology.stage_ontology_alignment(*args, "foreign", {"header": bad})


@pytest.fixture
def library(tmp_path):
    store = DomainStore(tmp_path / "library.db")
    return store, *seed(store, "library")


def test_history_unreviewed_assertions_and_other_domain(library):
    store, model, registry, revision = library
    _, _, other_revision = seed(store, "university")
    original = lookup(store, "library", revision, LOAN)
    assert original["predicate_meaning"]["status"] == "no_editorial_definition"
    assert original["rows"][0]["quote"] == PASSAGES[0]
    with ZipFile(io.BytesIO(build_ontology_bundle(store, "library", TOPIC, revision))) as archive:
        assert "predicate-notes.ttl" not in archive.namelist()
        assert "predicate_registry" not in json.loads(archive.read("domain-model.json"))
    reviewed = apply(store, "library", revision, {**model, "predicate_registry": registry})
    assert lookup(store, "library", reviewed, LOAN)["predicate_meaning"]["status"] == "assertion_reviewed"
    other_arrow = lookup(store, "library", reviewed, CARD)
    assert other_arrow["predicate_meaning"]["status"] == "predicate_reviewed_only"
    assert other_arrow["predicate_meaning"]["counts"]["assertion_readings"] == 0
    for part, expected in (
        ("examples", PASSAGES[0]),
        ("counterexamples", PASSAGES[2]),
        ("assertion_readings", PASSAGES[0]),
    ):
        args = dict(
            domain_id="library",
            topic_id=TOPIC,
            view="relation_meaning",
            revision=reviewed,
            **LOAN,
            part=part,
            limit=1,
        )
        assert ontology_tools(store)[-1](**args)["rows"][0]["witness"]["quote"] == expected
        assert ontology_tools(store)[-1](**args, offset=1)["rows"] == []
    assert other_arrow["rows"][0]["quote"] == PASSAGES[1]
    assert (
        lookup(store, "library", reviewed, BOOK)["predicate_meaning"]["status"] == "no_editorial_definition"
    )
    assert (
        lookup(store, "university", other_revision, LOAN)["predicate_meaning"]["status"]
        == "no_editorial_definition"
    )
    assert (
        lookup(store, "library", revision, LOAN)["predicate_meaning"]["status"] == "no_editorial_definition"
    )
    with pytest.raises(ValueError, match="canonical relationship"):
        lookup(store, "library", reviewed, {**LOAN, "from_id": "loan", "to_id": "branch"})
    with ZipFile(io.BytesIO(build_ontology_bundle(store, "library", TOPIC, reviewed))) as archive:
        raw = archive.read("predicate-notes.ttl")
        assert (
            json.loads(archive.read("validation.json"))["sha256"]["predicate-notes.ttl"]
            == hashlib.sha256(raw).hexdigest()
        )
        notes = Graph().parse(data=raw, format="turtle")
        assert len(list(notes.subjects(RDF.type, RDF.Statement))) == 2
        assert len(list(notes.subjects(RDF.type, KC.EditorialPredicateDefinition))) == 1
        assert not list(notes.triples((None, RDFS.domain, None))) and not list(
            notes.triples((None, RDFS.range, None))
        )
        assert not any(str(p).startswith(str(OWL)) for _, p, _ in notes)
        schema = Graph().parse(data=archive.read("ontology.ttl"), format="turtle")
        assert not set(schema).intersection(notes)
    retained = apply(store, "library", reviewed, model)
    assert lookup(store, "library", retained, LOAN)["predicate_meaning"]["reviewed_at_revision"] == reviewed
    cleared = apply(store, "library", retained, {**model, "predicate_registry": None})
    assert lookup(store, "library", cleared, LOAN)["predicate_meaning"]["status"] == "no_editorial_definition"
    assert lookup(store, "library", reviewed, LOAN)["predicate_meaning"]["status"] == "assertion_reviewed"


@pytest.mark.parametrize(
    "mutation",
    [
        "foreign_domain",
        "foreign_topic",
        "stale_review",
        "future_review",
        "bad_id",
        "reverse_arrow",
        "reverse_local",
        "other_source",
        "other_local",
        "quote",
        "locator",
        "digest",
        "same_predicate_boundary",
        "duplicate_card",
        "duplicate_example",
        "empty_role",
        "empty_scope",
        "unknown_endpoint",
    ],
)
def test_editorial_change_rejected_before_mutation(library, mutation):
    store, model, registry, current = library
    r = deepcopy(registry)
    card = r["definitions"][0]
    example = card["examples"][0]
    witness = example["witness"]
    changes = {
        "foreign_domain": lambda: r.update(domain_id="university"),
        "foreign_topic": lambda: r.update(topic_id="acquisitions"),
        "stale_review": lambda: r.update(reviewed_at_revision=current),
        "future_review": lambda: r.update(reviewed_at_revision=current + 2),
        "bad_id": lambda: card.update(predicate="../issues"),
        "reverse_arrow": lambda: example.update(from_id="loan", to_id="branch"),
        "reverse_local": lambda: witness.update(from_id="loan", to_id="branch"),
        "other_source": lambda: witness.update(source_id="other-guide"),
        "other_local": lambda: witness.update(**CARD),
        "quote": lambda: witness.update(quote=PASSAGES[1]),
        "locator": lambda: witness.update(locator="p2"),
        "digest": lambda: witness.update(sha256="0" * 64),
        "same_predicate_boundary": lambda: card.update(counterexamples=[example]),
        "duplicate_card": lambda: r["definitions"].append(card),
        "duplicate_example": lambda: card["examples"].append(example),
        "empty_role": lambda: card.update(subject_role=" "),
        "empty_scope": lambda: card.update(scope=""),
        "unknown_endpoint": lambda: example.update(to_id="publisher"),
    }
    changes[mutation]()
    with pytest.raises(ValueError):
        ontology.preview_domain_ontology(store, "library", TOPIC, current, {**model, "predicate_registry": r})
    assert store.open_domain("library")["domain"]["revision"] == current


def test_definition_with_no_documented_contrast(library):
    store, model, registry, current = library
    del registry["definitions"][0]["counterexamples"]
    current = apply(store, "library", current, {**model, "predicate_registry": registry})
    result = lookup(store, "library", current, LOAN)
    assert result["predicate_meaning"]["status"] == "assertion_reviewed"
    assert result["predicate_meaning"]["counts"]["counterexamples"] == 0


def test_pdf_and_graph_expose_reviewed_readings(library):
    store, model, registry, original = library
    revised = apply(store, "library", original, {**model, "predicate_registry": registry})
    read = ontology_tools(store)[-1]
    args = dict(domain_id="library", topic_id=TOPIC, revision=revised)
    edges = read(**args, view="graph", part="relations")["rows"]
    assert {e["predicate"] for e in edges if e.get("has_predicate_definition")} == {"issues"}
    result = read(**args, view="relation_meaning", part="counterexamples", **LOAN)
    assert result["rows"][0]["to_label"] == "Book"
    assert result["rows"][0]["witness"]["source_title"]
    snapshot = report_snapshot(store, "library", revised)
    reader = PdfReader(io.BytesIO(build_domain_report(approved_fixture(snapshot))))
    headings = {destination.title for destination in flat_outline(reader)}
    assert "Ontology concepts" in headings and "Reading the arrows" not in headings
    definition_page = next(pg for pg in reader.pages if "The branch issues the loan." in pg.extract_text())
    assert "Source 01 · p1" in " ".join(definition_page.extract_text().split())
    pdf = PdfReader(io.BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    pages = [" ".join(page.extract_text().split()) for page in pdf.pages]
    text = " ".join(pages)
    assert "Reading the arrows" in text
    assert "A record is issued by a branch." in text
    assert "Reviewed assertion · Branch → issues → Loan" in text
    assert "Contrast · Branch → reserves → Book" in text
    assert "\x00" not in text
    page = next(pg for pg in pdf.pages if "Reviewed assertion" in pg.extract_text())
    fonts = [ref.get_object() for ref in page["/Resources"]["/Font"].values()]
    arrow_font, = [f for f in fonts if "/ToUnicode" in f and b"<2192>" in f["/ToUnicode"].get_data()]
    assert arrow_font["/FontDescriptor"]["/FontFile2"].get_data()
    assert "Branch issues Loan Source 01 · p1" in text

    source = next(r for r in snapshot["items"] if r["kind"] == "source" and r["id"] == SOURCE)
    original = source["document"]["sha256"]
    source["document"]["sha256"] = "f" * 64
    archived = PdfReader(io.BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    text = " ".join(" ".join(page.extract_text().split()) for page in archived.pages)
    assert f"Branch issues Loan Source 01 · p1 · Archived text {original[:12]}" in text


def test_reader_explains_incoming_edges_and_requires_identity_for_editorial_terms(library, monkeypatch):
    from knowledge_catalog import domain_report_connections

    store, model, registry, original = library
    rev = apply(store, "library", original, {**model, "predicate_registry": registry})
    snapshot = report_snapshot(store, "library", rev)
    topic, = build_report_hierarchy(snapshot)["topics"]
    bundle = snapshot["ontology_models"][TOPIC]
    exact = DefinitionExamples(bundle, topic)
    key = ("branch", "issues", "loan")
    cite = next(p for p in exact.edges["loan"] if p["from_id"] == "branch")["evidence"][0]
    src, dest = topic["nodes"]["branch"], topic["nodes"]["loan"]
    coords = [cite[k] for k in ("source_id", "sha256", "locator", "quote")]
    sig = _signature(src["label"], src["definition"], "issues", dest["label"], dest["definition"],
                     *coords, cite["from_id"], cite["predicate"], cite["to_id"])
    template = "The {subject} issues a {object} to record what the patron borrowed."
    profile = {"readings": {"branch issues loan": {"sentence": template, "signature": sig}}}
    monkeypatch.setattr(domain_report_connections, "_profiles", lambda: {("library", TOPIC): profile})

    connections = Connections(bundle, topic, exact)
    assert connections.adjacent("loan") == [key]
    assert len(connections.adjacent("branch")) == 3
    assert connections.rows[key] == (template, cite)
    # A category containing only the target retains the inbound connection.
    assert key in connections.category({"id": "funds", "nodes": [{"id": "loan"}]})
    ref = next(p for (k, _, _), p in exact.passage_pins.items() if k == "loan")
    item = dict(domain_id="library", kind="glossary", id="loan", title="Loan", description=dest["definition"])
    assert connections.editorial(item, [ref]) == "loan"
    assert not connections.editorial({**item, "domain_id": "other"}, [ref])
    assert not connections.editorial({**item, "description": "A financial agreement."}, [ref])
    assert not connections.editorial(item, [{**ref, "quote": "Another paragraph."}])
    assert not connections.editorial(item, [{**ref, "source_is_current": False}])
    # The saved interpretation no longer applies if either role or the exact source passage changed.
    dest["definition"] = "An unrelated meaning."
    assert Connections(bundle, topic, exact).rows[key][0] != template
    dest["definition"] = item["description"]
    cite["quote"] = "A revised statement."
    assert Connections(bundle, topic, exact).rows[key][0] != template


def test_pdf_groups_identical_directed_readings_and_retains_each_witness(library):
    store, model, registry, base = library
    rev = apply(store, "library", base, {**model, "predicate_registry": registry})
    snapshot = report_snapshot(store, "library", rev)
    card = snapshot["ontology_models"][TOPIC]["model"]["predicate_registry"]["definitions"][0]
    first = card["examples"][0]
    first["interpretation"] = "Lending is available at this branch."
    second = deepcopy(first)
    second["witness"].update(locator="p2", quote="Patrons may borrow from this location.")
    different_scope = {**deepcopy(first), "interpretation": "The rule applies on staffed days."}
    opposite = {**deepcopy(first), "from_id": "loan", "to_id": "branch"}
    card["examples"] = [first, different_scope, opposite, second]
    doc = PdfReader(io.BytesIO(build_domain_report(approved_fixture(snapshot), include_specimens=True)))
    text = " ".join(" ".join(p.extract_text().split()) for p in doc.pages)
    assert text.count("Reviewed assertion · Branch → issues → Loan") == 2
    assert text.count("Reviewed assertion · Loan → issues → Branch") == 1
    assert text.count(first["interpretation"]) == 2
    assert text.count(different_scope["interpretation"]) == 1
    assert "Patrons may borrow from this location. Source 01 · p2" in text
    assert "Contrast · Branch → reserves → Book" in text


@pytest.mark.parametrize("mutation", ["hash", "direction", "extra_axiom", "remove_notes", "model_quote"])
def test_archive_replay_detects_modified_evidence_and_rdf(library, mutation):
    store, model, registry, current = library
    current = apply(store, "library", current, {**model, "predicate_registry": registry})
    pristine = build_ontology_bundle(store, "library", TOPIC, current)
    assert validate_archive(io.BytesIO(pristine))["status"] == "passed"
    with ZipFile(io.BytesIO(pristine)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    validation = json.loads(files["validation.json"])
    notes = files["predicate-notes.ttl"]
    if mutation == "remove_notes":
        del files["predicate-notes.ttl"]
    elif mutation == "model_quote":
        data = json.loads(files["analysis.json"])
        data["model"]["predicate_registry"]["definitions"][0]["examples"][0]["witness"]["quote"] = PASSAGES[1]
        files["analysis.json"] = json.dumps(data).encode()
    elif mutation == "hash":
        validation["sha256"]["predicate-notes.ttl"] = "0" * 64
    else:
        if mutation == "direction":
            notes = notes.replace(b"22-rdf-syntax-ns#subject", b"22-rdf-syntax-ns#object")
        else:
            notes += b"<urn:property> <http://www.w3.org/2000/01/rdf-schema#range> <urn:class> .\n"
        files["predicate-notes.ttl"] = notes
        validation["sha256"]["predicate-notes.ttl"] = hashlib.sha256(notes).hexdigest()
    files["validation.json"] = json.dumps(validation).encode()
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    report = validate_archive(buf)
    assert report["status"] == "failed"
    assert any(r["kind"] == "predicate_registry" for r in report["rows"])
