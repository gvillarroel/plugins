"""Verify source and shared graph omissions across editorial revisions."""

from io import BytesIO
from zipfile import ZipFile

from rdflib import Graph, RDF, URIRef
from rdflib.namespace import SKOS
from test_domain_ontology import apply, create_domain, documents, graph, model, revision, stage

from knowledge_catalog import domain_ontology
from knowledge_catalog.domain_ontology_bundle import KC, build_ontology_bundle
from knowledge_catalog.domain_ontology_tools import ontology_tools
from knowledge_catalog.domain_rdf_graph import rdf_iri
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore


def test_source_omissions_are_paged_scoped_and_cited(tmp_path):
    store = DomainStore(tmp_path / "source.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    beta = next(d for d in documents() if d["id"] == "beta-reference")
    local = graph(beta)
    local["relations"].append(
        dict(from_id="router", to_id="router", predicate="routes", locator="p1", quote=beta["text"])
    )
    scope = dict(domain_id="tools", topic_id="task-runtimes")
    read = next(f for f in ontology_tools(store) if f.__name__ == "read_domain_ontology")
    selection = {**scope, "source_id": beta["id"], "part": "omitted"}
    prior = read(view="staged_source", **selection)["source"]["stage_id"]
    staged_update = domain_ontology.stage_source_ontology(
        store, **scope, expected_revision=revision(store), source=local, expected_stage_id=prior
    )
    staged = read(view="staged_source", **selection)
    expected = [("router", "only_self_reference"), ("worker", "no_recorded_relation")]
    assert [(x["id"], x["reason"]) for x in staged["rows"]] == expected
    first = apply(store)["analysis_revision"]
    direct = domain_tools(store)["read_domain_document"]
    args = dict(view="source", revision=first, limit=1, **selection)
    left = read(**args)
    right = read(**args, offset=left["next_offset"])
    assert left["source_omissions_available"] and left["part"] == "omitted"
    assert (left["total"], left["counts"]["concepts"], left["counts"]["omitted"], right["next_offset"]) == (
        2,
        2,
        2,
        None,
    )
    rows = left["rows"] + right["rows"]
    assert [(r["id"], r["reason"]) for r in rows] == expected
    for row in rows:
        assert (row["domain_id"], row["topic_id"], row["source_id"], row["sha256"]) == (
            "tools",
            "task-runtimes",
            "beta-reference",
            beta["sha256"],
        )
        assert row["analysis_revision"] == first
        citation = direct(**row["read_domain_document"])["passages"]
        assert [p["text"] for p in citation] == [row["quote"]]
    other = read(**{**args, "source_id": "alpha-reference"})
    assert other["rows"] == [] and other["total"] == 0
    # Same IDs and captures, new source graph. Now the two terms have a real neighbor.
    local["relations"].append(
        dict(from_id="router", to_id="worker", predicate="addresses", locator="p1", quote=beta["text"])
    )
    domain_ontology.stage_source_ontology(
        store,
        **scope,
        expected_revision=revision(store),
        source=local,
        expected_stage_id=staged_update["stage_id"],
    )
    second = apply(store)["analysis_revision"]
    assert second != first and read(**{**args, "revision": second})["total"] == 0
    assert read(**args)["total"] == 2


def test_retracted_last_neighbor_is_withheld_until_a_supported_relation_returns(tmp_path):
    store = DomainStore(tmp_path / "history.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    scope = {"domain_id": "tools", "topic_id": "task-runtimes"}
    read = next(f for f in ontology_tools(store) if f.__name__ == "read_domain_ontology")
    key = "worker", "executes", "task"
    # A local assertion and exact-alignment record survive each editorial revision.
    # Only the classification of the arrow in the shared schema changes.
    editions = []
    exports = []
    for role in ("schema", "observation", "schema"):
        candidate = model()
        candidate["schema_review"]["relations"][0]["role"] = role
        base = revision(store)
        proposal = domain_ontology.preview_domain_ontology(
            store, **scope, expected_revision=base, model=candidate
        )
        counts = (2, 1) if role == "schema" else (0, 0)
        gate = proposal["schema_publication"]
        assert (gate["published_concepts"], gate["published_relations"]) == counts
        applied = domain_ontology.apply_domain_ontology(
            store, **scope, expected_revision=base, proposal_id=proposal["proposal_id"]
        )
        assert gate == applied["schema_publication"]
        editions.append(applied["analysis_revision"])
        data = build_ontology_bundle(store, **scope, expected_revision=applied["domain_revision"])
        with ZipFile(BytesIO(data)) as z:
            schema = Graph().parse(data=z.read("ontology.ttl"), format="turtle")
            evidence = Graph().parse(data=z.read("data.ttl"), format="turtle")
            for cid in (key[0], key[2]):
                term = URIRef(rdf_iri("tools", "task-runtimes", "canonical", cid))
                assert ((term, RDF.type, SKOS.Concept) in schema) == (role == "schema")
                assert ((term, RDF.type, KC.WorkingConcept) in evidence) == (role == "observation")
            exports.append(z.read("source-rdf/alpha-reference.ttl"))
    assert len(set(exports)) == 1
    for rev, active in zip(editions, (True, False, True), strict=True):
        args = {**scope, "view": "graph", "revision": rev}
        edges = read(**args, part="relations")["rows"]
        nodes = {n["id"] for n in read(**args, part="concepts")["rows"]}
        omitted = {n["id"] for n in read(**args, part="omitted")["rows"]}
        assert {(e["from_id"], e["predicate"], e["to_id"]) for e in edges} == ({key} if active else set())
        assert nodes == ({"worker", "task"} if active else set())
        assert nodes.isdisjoint(omitted) and nodes | omitted == {"worker", "task", "gateway", "router"}
