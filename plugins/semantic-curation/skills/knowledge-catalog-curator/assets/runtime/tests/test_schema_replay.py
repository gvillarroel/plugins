import json
from zipfile import ZipFile

import pytest
from rdflib import RDF, Graph, Literal, URIRef
from rdflib.namespace import OWL, SKOS

from knowledge_catalog.domain_ontology_bundle import KC
from knowledge_catalog.domain_rdf_graph import rdf_iri
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.schema_replay import validate_archive


def iri(*parts):
    return URIRef(rdf_iri("lab", "interfaces", *parts))


def bundle():
    concrete = {"id": "acme-cli", "label": "Acme CLI", "definition": "A client shipped by Acme."}
    reusable = {"id": "client", "label": "Client", "definition": "An interface that submits a request."}
    edge = {"from_id": "acme-cli", "predicate": "is-a", "to_id": "client"}
    review = {
        "aliases": ["Acme"],
        "concepts": [
            {"id": "client", "role": "schema", "reason": "Reusable interface type."},
            {"id": "acme-cli", "role": "specimen", "reason": "Identifies a particular implementation."},
        ],
        "relations": [{**edge, "role": "observation", "reason": "Type assignment for one named client."}],
    }
    return {
        "domain_id": "lab",
        "topic_id": "interfaces",
        "analysis_revision": 2,
        "subjects": [{"id": "acme", "label": "Acme"}],
        "model": {
            "title": "Interfaces",
            "concepts": [reusable, concrete],
            "relations": [edge],
            "schema_review": review,
        },
    }


def test_packaged_ontology_must_match_its_review(tmp_path):
    topic = bundle()
    graph = Graph()
    graph.add((iri("domain-ontology"), OWL.versionInfo, Literal(2)))
    node = iri("canonical", "client")
    for prop, value in [
        (RDF.type, KC.CanonicalConcept),
        (RDF.type, SKOS.Concept),
        (SKOS.prefLabel, Literal("Client")),
        (SKOS.definition, Literal("An interface that submits a request.")),
    ]:
        graph.add((node, prop, value))
    path = tmp_path / "ontology.zip"

    def check():
        with ZipFile(path, "w") as z:
            z.writestr("analysis.json", json.dumps(topic))
            z.writestr("ontology.ttl", graph.serialize(format="turtle"))
        return validate_archive(path)

    assert check()["status"] == "passed"
    graph.add((iri("canonical", "acme-cli"), iri("relation", "is-a"), node))
    found = check()
    assert found["status"] == "failed"
    assert {"rdf_relation", "rdf_concept_reference"} <= {row["kind"] for row in found["rows"]}
    del topic["model"]["schema_review"]
    assert check()["status"] == "unreviewed"


def test_open_domain_keeps_a_named_implementation_out_of_schema_focus():
    class Store:
        def execute(self, action, args):
            assert args["domain_id"] == "lab"
            if action == "open_domain":
                return {"ontology_topics": [{"topic_id": "interfaces", "analysis_revision": 2}]}
            assert action == "read_domain_ontology" and args["revision"] == 2
            return {"model": bundle()}

    open_domain = domain_tools(Store())["open_domain"]
    assert (
        open_domain("lab", "ontology_graph", concept_id="client")["graph_focus"]["topic_id"] == "interfaces"
    )
    with pytest.raises(ValueError, match="catalogued_graph"):
        open_domain("lab", "ontology_graph", concept_id="acme-cli")
    focus = open_domain("lab", "catalogued_graph", concept_id="acme-cli")["graph_focus"]
    assert (focus["layer"], focus["concept_id"]) == ("catalogued", "acme-cli")
