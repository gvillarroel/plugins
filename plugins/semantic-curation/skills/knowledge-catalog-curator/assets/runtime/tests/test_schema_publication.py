"""Exercise the connectivity boundary in preview, release, and independent RDF replay."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.namespace import OWL, PROV, SKOS
from test_domain_ontology import create_domain, documents, graph, model, revision, stage

from knowledge_catalog import domain_ontology as ontology
from knowledge_catalog.domain_ontology_bundle import KC, build_ontology_bundle
from knowledge_catalog.domain_rdf_graph import rdf_iri
from knowledge_catalog.domain_schema_review import (
    publication_review,
    published_schema_model,
    source_relation_witnesses,
)
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.schema_replay import validate_archive


def sample():
    return {
        "domain_id": "tools",
        "model": model(),
        "sources": [graph(d) for d in documents()],
        "subjects": [],
    }


def add_loop(bundle, idx, key):
    source = bundle["sources"][idx]
    edge = {"from_id": key, "to_id": key, "predicate": "repeats"}
    source["relations"].append({**edge, "quote": source["concepts"][0]["quote"], "locator": "p1"})
    bundle["model"]["relations"].append({**edge, "evidence": [{"source_id": source["source_id"], **edge}]})
    bundle["model"]["schema_review"]["relations"].append(
        {**edge, "role": "schema", "reason": "Documented reflexive assertion."}
    )


def test_self_relationships_are_preserved_only_for_nodes_with_another_neighbor():
    bundle = sample()
    add_loop(bundle, 0, "worker")
    add_loop(bundle, 1, "router")
    bundle["model"]["map_focus"] = ["router", "task"]
    bundle["model"]["report_groups"] = [{"id": "g", "label": "G", "definition": "G", "concepts": ["router"]}]
    w = source_relation_witnesses(bundle)["alpha-reference", "worker", "executes", "task"]
    assert (w["source_title"], w["source_url"]) == ("alpha-reference", "")
    review = publication_review(bundle)
    assert (review["status"], review["published_concepts"], review["published_relations"]) == ("passed", 2, 2)
    assert [n["id"] for n in review["withheld_concepts"]] == ["gateway", "router"]
    assert all(n["alignments"] for n in review["withheld_concepts"])
    published = published_schema_model(bundle)
    assert [(r["from_id"], r["to_id"]) for r in published["relations"]] == [
        ("worker", "task"),
        ("worker", "worker"),
    ]
    assert published["map_focus"] == ["task"] and published["report_groups"] == []


def test_independently_witnessed_components_can_both_be_published():
    bundle = sample()
    source = bundle["sources"][1]
    local = dict(source["concepts"][0], id="request", label="Request", definition="An input to a router.")
    source["concepts"].append(local)
    pair = {"from_id": "router", "predicate": "sends", "to_id": "request"}
    source["relations"].append({**pair, "locator": local["locator"], "quote": local["quote"]})
    domain = bundle["model"]
    domain["concepts"].append({k: local[k] for k in ("id", "label", "definition")})
    domain["schema_review"]["concepts"].append(
        {"id": "request", "role": "schema", "reason": "Reusable input."}
    )
    domain["mappings"].append(
        {
            "source_id": source["source_id"],
            "local_id": "request",
            "canonical_id": "request",
            "match": "equivalent",
            "rationale": "Identical role.",
        }
    )
    domain["relations"].append({**pair, "evidence": [{**pair, "source_id": source["source_id"]}]})
    domain["schema_review"]["relations"].append(
        {**pair, "role": "schema", "reason": "A router sends requests."}
    )
    result = publication_review(bundle)
    assert (result["published_concepts"], result["published_relations"]) == (4, 2)
    assert [n["id"] for n in result["withheld_concepts"]] == ["gateway"]


def test_mismatched_preview_receipt_never_applies(tmp_path):
    store = DomainStore(tmp_path / "preview.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    rev = revision(store)
    args = store, "tools", "task-runtimes", rev
    preview = ontology.preview_domain_ontology(*args, model())
    with store._transaction(write=True) as conn:
        key = ("tools", "task-runtimes", preview["proposal_id"])
        bundle = json.loads(
            conn.execute(
                "SELECT bundle FROM ontology_proposals WHERE domain_id=? AND topic_id=? AND id=?", key
            ).fetchone()[0]
        )
        bundle["schema_publication"]["withheld_concepts"] = []
        conn.execute(
            "UPDATE ontology_proposals SET bundle=? WHERE domain_id=? AND topic_id=? AND id=?",
            (json.dumps(bundle), *key),
        )
    with pytest.raises(ValueError, match="publication review"):
        ontology.apply_domain_ontology(*args, preview["proposal_id"])
    assert revision(store) == rev


@pytest.mark.parametrize(
    "damage",
    [
        "empty-quote",
        "empty-locator",
        "invalid-digest",
        "foreign-domain",
        "narrower",
        "reverse",
        "no-witness",
        "dangling-local",
        "ambiguous-identity",
    ],
)
def test_unresolved_witnesses_cannot_count_as_neighbors(damage):
    bundle = sample()
    source = bundle["sources"][0]
    local = source["relations"][0]
    mapping = bundle["model"]["mappings"][0]
    if damage == "empty-quote":
        local["quote"] = "   "
    elif damage == "empty-locator":
        local["locator"] = ""
    elif damage == "invalid-digest":
        source["sha256"] = None
    elif damage == "foreign-domain":
        source["domain_id"] = "elsewhere"
    elif damage == "narrower":
        mapping["match"] = "narrower"
    elif damage == "reverse":
        local["from_id"], local["to_id"] = local["to_id"], local["from_id"]
    elif damage == "no-witness":
        bundle["model"]["relations"][0]["evidence"] = []
    elif damage == "dangling-local":
        source["concepts"].pop()
    else:
        bundle["model"]["mappings"].append({**mapping, "canonical_id": "router"})
    result = publication_review(bundle)
    assert result["status"] == "failed"
    assert result["invalid_relations"] == [{"from_id": "worker", "predicate": "executes", "to_id": "task"}]
    assert published_schema_model(bundle)["concepts"] == []


@pytest.mark.parametrize("layer", ["source", "concept", "local-relation", "mapping", "reference"])
@pytest.mark.parametrize(
    "field,value", [("domain_id", "foreign"), ("topic_id", "other-topic"), ("stage_id", "0" * 64)]
)
def test_explicit_foreign_or_stale_scope_cannot_establish_a_neighbor(layer, field, value):
    bundle = sample()
    bundle["topic_id"] = "task-runtimes"
    src = bundle["sources"][0]
    record = {
        "source": src,
        "concept": src["concepts"][0],
        "local-relation": src["relations"][0],
        "mapping": bundle["model"]["mappings"][0],
        "reference": bundle["model"]["relations"][0]["evidence"][0],
    }[layer]
    record[field] = value
    assert publication_review(bundle)["status"] == "failed"


def test_a_valid_stage_digest_remains_usable_until_the_source_graph_changes():
    bundle = sample()
    source = bundle["sources"][0]
    staged = ontology._digest(source)
    source["stage_id"] = staged
    bundle["model"]["relations"][0]["evidence"][0]["stage_id"] = staged
    assert publication_review(bundle)["status"] == "passed"
    source["relations"][0]["quote"] = "different evidence"
    assert publication_review(bundle)["status"] == "failed"


def test_topic_header_counts_the_published_graph_on_read(tmp_path):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    store = DomainStore(tmp_path / "headers.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    rev = revision(store)
    proposed = ontology.preview_domain_ontology(store, "tools", "task-runtimes", rev, model())
    applied = ontology.apply_domain_ontology(store, "tools", "task-runtimes", rev, proposed["proposal_id"])
    read = {f.__name__: f for f in ontology_tools(store)}["read_domain_ontology"]
    scope = dict(domain_id="tools", topic_id="task-runtimes", revision=applied["analysis_revision"])
    total = read(**scope)["schema_publication"]
    src = read(**scope, view="source", source_id="alpha-reference", part="observations")
    graph = read(**scope, view="graph", part="concepts")
    assert src["schema_publication"] == total
    assert total["published_concepts"] == graph["counts"]["concepts"]
    assert total["published_relations"] == graph["counts"]["relations"]
    assert total["omitted_concepts"] == graph["counts"]["omitted_concepts"] == 2


@pytest.fixture
def archive(tmp_path):
    store = DomainStore(tmp_path / "domain.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    args = store, "tools", "task-runtimes"
    rev = revision(store)
    pre = ontology.preview_domain_ontology(*args, rev, model())
    assert pre["schema_publication"]["withheld_concepts"] == ["gateway", "router"]
    applied = ontology.apply_domain_ontology(*args, rev, pre["proposal_id"])
    assert pre["schema_publication"] == applied["schema_publication"]
    payload = build_ontology_bundle(*args, applied["analysis_revision"])
    assert validate_archive(BytesIO(payload))["status"] == "passed"
    with ZipFile(BytesIO(payload)) as z:
        return {n: z.read(n) for n in z.namelist()}


@pytest.mark.parametrize(
    "mutation,code",
    [
        ("declaration", "rdf_connectivity"),
        ("group", "rdf_group_membership"),
        ("iri-as-predicate", "rdf_concept_reference"),
        ("stale-group", "rdf_report-group_reference"),
        ("drop-data-proof", "rdf_witness"),
        ("lost-provenance", "rdf_provenance"),
        ("orphan-class", "rdf_class"),
        ("missing-working-term", "working_term"),
        ("drop-review", "publication_review"),
        ("drop-marker", "publication_review"),
    ],
)
def test_packaged_rdf_and_working_material_must_agree(archive, mutation, code):
    def iri(*parts):
        return URIRef(rdf_iri("tools", "task-runtimes", *parts))

    name = (
        "data.ttl"
        if mutation in {"drop-data-proof", "lost-provenance", "missing-working-term"}
        else "ontology.ttl"
    )
    g = Graph().parse(data=archive[name], format="turtle")
    orphan, worker, group = (
        iri("canonical", "router"),
        iri("canonical", "worker"),
        iri("report-group", "stale"),
    )
    if mutation == "declaration":
        g.add((orphan, RDF.type, SKOS.Concept))
        g.add((orphan, iri("relation", "repeats"), orphan))
    elif mutation == "group":
        g.add((group, SKOS.member, orphan))
    elif mutation == "iri-as-predicate":
        g.add((worker, orphan, Literal("stale")))
    elif mutation == "stale-group":
        g.add((group, SKOS.prefLabel, Literal("stale")))
    elif mutation == "drop-data-proof":
        g.remove((iri("edge", "alpha-reference", "worker", "executes", "task"), KC.quote, None))
    elif mutation == "lost-provenance":
        g.remove((None, PROV.wasDerivedFrom, None))
    elif mutation == "orphan-class":
        g.add((URIRef("urn:other:concept"), RDF.type, OWL.Class))
    elif mutation == "missing-working-term":
        g.remove((orphan, RDF.type, KC.WorkingConcept))
    elif mutation == "drop-review":
        del archive["publication-review.json"]
    else:
        validation = json.loads(archive["validation.json"])
        del validation["publication_policy"]
        archive["validation.json"] = json.dumps(validation).encode()
    archive[name] = g.serialize(format="turtle", encoding="utf8")
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        for name, data in archive.items():
            z.writestr(name, data)
    checked = validate_archive(buf)
    assert checked["status"] == "failed"
    assert code in {r["kind"] for r in checked["rows"]}
