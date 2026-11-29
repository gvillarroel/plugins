import json
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from rdflib import RDF, Graph, URIRef
from rdflib.namespace import PROV, SKOS
from test_domain_ontology import create_domain, documents, graph, model, revision, stage

from knowledge_catalog import domain_ontology as ontology
from knowledge_catalog.domain_ontology_bundle import KC, build_ontology_bundle
from knowledge_catalog.domain_rdf_graph import rdf_iri
from knowledge_catalog.domain_schema_review import schema_audit, schema_model
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.schema_replay import validate_archive
from knowledge_catalog.specimen_replay import replay_specimens

TOPIC = "task-runtimes"


@pytest.fixture
def store(tmp_path):
    catalog = DomainStore(tmp_path / "review.db")
    create_domain(catalog)
    catalog.semantic._save_web_pages("tools", revision(catalog), documents())
    return catalog


def scoped_model():
    bundle = model()
    terms = {c["id"]: c for c in bundle["concepts"]}
    terms["router"]["label"] = "VendorX Runtime"
    terms["gateway"]["definition"] = "Gateway availability for VendorX."
    review = bundle["schema_review"]
    review["aliases"] = ["VendorX", "Ollama", "Llama", "Lama"]
    decisions = {c["id"]: c for c in review["concepts"]}
    decisions["router"].update(role="specimen", reason="Named implementation from one guide.")
    decisions["gateway"].update(role="observation", reason="Vendor-specific availability statement.")
    review["relations"][0].update(role="observation", reason="Execution for this implementation only.")
    bundle["map_focus"] = ["router", "worker"]
    bundle["report_groups"] = [
        dict(id="execution", label="Execution", definition="Execution vocabulary.", concepts=list(terms))
    ]
    bundle["specimen_cases"] = [
        {"id": "beta-router", "subject_id": "beta", "concept_id": "router", "expected": "present"}
    ]
    return bundle


def test_review_projects_only_reusable_assertions_and_retains_specimen_evidence(store):
    stage(store)
    rev = revision(store)
    args = (store, "tools", TOPIC)
    review = scoped_model()
    proposal = ontology.preview_domain_ontology(*args, rev, review)
    audit = proposal["schema_validation"]
    assert (audit["status"], audit["schema_concepts"], audit["schema_relations"]) == ("passed", 2, 0)
    assert proposal["schema_publication"]["published_concepts"] == 0
    assert proposal["schema_publication"]["withheld_concepts"] == ["task", "worker"]
    assert (audit["observation_concepts"], audit["specimen_concepts"], audit["observation_relations"]) == (
        1,
        1,
        1,
    )
    applied = ontology.apply_domain_ontology(*args, rev, proposal["proposal_id"])["analysis_revision"]
    read = domain_tools(store)["read_domain_ontology"]

    def page(view, **kwargs):
        return read("tools", TOPIC, view=view, revision=applied, **kwargs)

    assert page("graph")["rows"] == []
    assert page("graph", part="relations")["total"] == 0
    assert page("catalogued_graph")["total"] == 2
    assert page("catalogued_graph", part="relations")["rows"][0]["role"] == "observation"
    assert page("schema_validation")["total"] == 0
    raw = ontology.read_domain_ontology(*args, "model", revision=applied)["model"]
    projected = schema_model(raw)
    assert projected["map_focus"] == ["worker"]
    assert projected["report_groups"][0]["concepts"] == ["worker", "task"]
    assert len(raw["model"]["concepts"]) == 4
    payload = build_ontology_bundle(*args, applied)
    assert validate_archive(BytesIO(payload))["status"] == "passed"
    assert replay_specimens(BytesIO(payload))["status"] == "passed"
    with ZipFile(BytesIO(payload)) as z:
        assert json.loads(z.read("schema-validation.json"))["analysis_revision"] == applied
        assert json.loads(z.read("schema-review.json")) == review["schema_review"]
        terms, data = [
            Graph().parse(data=z.read(name), format="turtle") for name in ("ontology.ttl", "data.ttl")
        ]

    def iri(*parts):
        return URIRef(rdf_iri("tools", TOPIC, *parts))

    worker, task, router, gateway = (iri("canonical", key) for key in ("worker", "task", "router", "gateway"))
    assert set(terms.subjects(RDF.type, KC.CanonicalConcept)) == set()
    assert set(terms.objects(iri("report-group", "execution"), SKOS.member)) == set()
    assert set(data.subjects(RDF.type, KC.WorkingConcept)) == {worker, task}
    assert {router, gateway}.isdisjoint(terms.all_nodes())
    assert (router, RDF.type, KC.SpecimenTerm) in data
    assert (gateway, RDF.type, KC.ScopedObservationConcept) in data
    edge = iri("canonical-edge", "worker", "executes", "task")
    assert (edge, RDF.type, KC.ScopedRelation) in data
    assert (edge, PROV.wasDerivedFrom, iri("edge", "alpha-reference", "worker", "executes", "task")) in data
    assert (worker, iri("relation", "executes"), task) not in terms + data
    assert (
        iri("local", "alpha-reference", "worker"),
        iri("relation", "executes"),
        iri("local", "alpha-reference", "task"),
    ) in data


@pytest.mark.parametrize(
    "label",
    [
        "Codex",
        "Ollama plugin",
        "OllamaService",
        "Llama adapter",
        "Lama",
        "Specimen F",
        "SpecimenF",
        "specimen_f_context",
    ],
)
def test_specimen_alias_and_placeholder_cannot_be_an_ontology_node(label):
    data = scoped_model()
    data["concepts"][0]["label"] = label
    bundle = {"model": data, "subjects": [{"id": "codex", "label": "Codex"}], "review_state": "proposed"}
    audit = schema_audit(bundle)
    assert audit["status"] == "failed"
    assert {row["id"] for row in audit["rows"] if row["code"] == "specimen_name"} == {"worker"}
    assert schema_model(bundle)["concepts"] == []


def test_short_specimen_alias_does_not_match_inside_a_generic_word():
    data = scoped_model()
    data["concepts"][0]["label"] = "API pipeline"
    bundle = {"model": data, "subjects": [{"id": "pi", "label": "Pi"}]}
    assert schema_audit(bundle)["status"] == "passed"


@pytest.mark.parametrize(
    "alias,stem",
    [("ChatGPT", "chatgpt"), ("OpenCode", "opencode"), ("OpenAI", "openai"), ("GitHub", "github")],
)
def test_product_spelling_in_schema_identifier_survives_case_folding(alias, stem):
    identifier = stem + "-adapter"
    term = {"id": identifier, "label": "Adapter", "definition": "A component translating requests."}
    model = {
        "title": "Interfaces",
        "concepts": [term],
        "relations": [],
        "schema_review": {
            "aliases": [alias],
            "concepts": [{"id": identifier, "role": "schema", "reason": "Neutral label."}],
            "relations": [],
        },
    }
    audit = schema_audit({"model": model})
    assert audit["status"] == "failed"
    assert audit["rows"][0]["id"] == identifier
    assert audit["rows"][0]["message"].startswith("id refers to a specimen")


def test_incomplete_or_inconsistent_decisions_cannot_be_applied(store):
    stage(store)
    args = (store, "tools", TOPIC, revision(store))
    raw = scoped_model()
    del raw["schema_review"]
    raw["concepts"][0]["definition"] = "The Alpha worker."
    proposal = ontology.preview_domain_ontology(*args, raw)
    assert proposal["schema_validation"]["status"] == "unreviewed"
    with pytest.raises(ValueError, match="Schema validation unreviewed"):
        ontology.apply_domain_ontology(*args, proposal["proposal_id"])
    page = domain_tools(store)["read_domain_ontology"]
    assert page("tools", TOPIC, view="graph", proposal_id=proposal["proposal_id"])["total"] == 0
    errors = page("tools", TOPIC, view="schema_validation", proposal_id=proposal["proposal_id"])["rows"]
    assert {e["code"] for e in errors} == {"missing_review", "specimen_name"}
    historical = {"model": raw, "review_state": "applied"}
    assert schema_model(historical) is raw
    bad = scoped_model()
    review = bad["schema_review"]
    review["concepts"][0]["role"] = "observation"
    del review["concepts"][1]
    review["concepts"].extend([review["concepts"][0], {**review["concepts"][0], "id": "unrelated"}])
    review["relations"][0]["role"] = "schema"
    p = ontology.preview_domain_ontology(*args, bad)
    issues = page("tools", TOPIC, view="schema_validation", proposal_id=p["proposal_id"])["rows"]
    assert {"scoped_endpoint", "missing_decision", "duplicate_decision", "unknown_resource"} <= {
        i["code"] for i in issues
    }
    with pytest.raises(ValueError, match="Schema validation failed"):
        ontology.apply_domain_ontology(*args, p["proposal_id"])
    assert revision(store) == args[-1]


def test_review_inheritance_is_bound_to_meanings_and_source_pins(store):
    stage(store)
    args = (store, "tools", TOPIC)
    base = scoped_model()
    rev = revision(store)
    p = ontology.preview_domain_ontology(*args, rev, base)
    applied = ontology.apply_domain_ontology(*args, rev, p["proposal_id"])["analysis_revision"]
    implicit = deepcopy(base)
    del implicit["schema_review"]
    implicit["map_focus"] = ["task"]
    assert (
        ontology.preview_domain_ontology(*args, applied, implicit)["schema_validation"]["status"] == "passed"
    )
    changed = deepcopy(implicit)
    changed["concepts"][0]["definition"] = "New product-specific operational meaning."
    p = ontology.preview_domain_ontology(*args, applied, changed)
    with pytest.raises(ValueError, match="Schema validation unreviewed"):
        ontology.apply_domain_ontology(*args, applied, p["proposal_id"])

    explicit = deepcopy(base)
    del explicit["schema_review"]["aliases"]
    explicit["concepts"][0]["definition"] = "Supported by Ollama."
    p = domain_tools(store)["preview_domain_ontology"]("tools", TOPIC, applied, explicit)
    assert p["schema_validation"]["status"] == "failed"

    # Same captured document, different extraction and witness: the old review cannot silently transfer.
    source = graph(documents()[0])
    source["relations"][0]["quote"] = "worker executes tasks remotely"
    current_stage = ontology.read_domain_ontology(*args, "staged_source", source_id=source["source_id"])
    ontology.stage_source_ontology(*args, applied, source, current_stage["source"]["stage_id"])
    p = ontology.preview_domain_ontology(*args, applied, implicit)
    assert p["schema_validation"]["status"] == "unreviewed"
    with pytest.raises(ValueError, match="Schema validation unreviewed"):
        ontology.apply_domain_ontology(*args, applied, p["proposal_id"])
    p = ontology.preview_domain_ontology(*args, applied, base)
    assert p["schema_validation"]["status"] == "passed"
    latest = ontology.apply_domain_ontology(*args, applied, p["proposal_id"])["analysis_revision"]
    old = ontology.read_domain_ontology(*args, "source", source_id=source["source_id"], revision=applied)
    new = ontology.read_domain_ontology(*args, "source", source_id=source["source_id"], revision=latest)
    assert old["source"]["relations"][0]["quote"] == documents()[0]["text"]
    assert new["source"]["relations"][0]["quote"] == source["relations"][0]["quote"]
