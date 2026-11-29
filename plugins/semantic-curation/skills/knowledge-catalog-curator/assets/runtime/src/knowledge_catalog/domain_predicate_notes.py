"""Editorial predicate meanings bound to the evidence of one versioned topic."""

from rdflib import RDF, SKOS, Graph, Literal, Namespace, URIRef
from rdflib.namespace import PROV

from .domain_rdf_graph import rdf_iri
from .domain_schema_review import published_schema_model, relation_key

KC = Namespace("urn:knowledge-catalog:vocabulary:")


def validate_registry(bundle):
    registry = bundle["model"].get("predicate_registry")
    if registry is None:
        return
    if (registry["domain_id"], registry["topic_id"]) != (bundle["domain_id"], bundle["topic_id"]):
        raise ValueError("Predicate definitions belong to another domain or topic.")
    if not 1 <= registry["reviewed_at_revision"] <= bundle["analysis_revision"]:
        raise ValueError("Predicate definitions reference an unavailable review revision.")

    sources = {s["source_id"]: s for s in bundle["sources"] if s["status"] == "analyzed"}
    local = {(sid, *relation_key(e)): e for sid, s in sources.items() for e in s["relations"]}
    canonical = {
        relation_key(e): {(w["source_id"], *relation_key(w)) for w in e["evidence"]}
        for e in bundle["model"]["relations"]
    }
    published = {relation_key(e) for e in published_schema_model(bundle)["relations"]}
    definitions = set()
    for card in registry["definitions"]:
        predicate = card["predicate"]
        if predicate in definitions:
            raise ValueError(f"Duplicate editorial definition for {predicate}.")
        definitions.add(predicate)
        for collection in ("examples", "counterexamples"):
            seen = set()
            for example in card[collection]:
                triple = relation_key(example)
                positive = collection == "examples"
                if (triple[1] == predicate) != positive:
                    raise ValueError(
                        "An example must use the described predicate; a contrast must cite a different predicate."
                    )
                if triple not in canonical or positive and triple not in published:
                    raise ValueError(
                        "Choose an existing directed assertion; positive examples must belong to the published schema."
                    )
                witness = example["witness"]
                sid = witness["source_id"]
                key = (sid, *relation_key(witness))
                if (triple, key) in seen:
                    raise ValueError("Duplicate assertion and passage in this definition.")
                seen.add((triple, key))
                if key not in canonical[triple] or key not in local:
                    raise ValueError(
                        "The source-local witness does not support that directed canonical assertion."
                    )
                actual = local[key]
                if (witness["sha256"], witness["locator"], witness["quote"]) != (
                    sources[sid]["sha256"],
                    actual["locator"],
                    actual["quote"],
                ):
                    raise ValueError("The reviewed quotation, locator or source pin has changed.")


def relation_meaning(bundle, triple):
    """Return the card's heading and pageable case lists after the caller resolves the assertion."""
    registry = bundle["model"].get("predicate_registry")
    card = next((c for c in (registry or {}).get("definitions", []) if c["predicate"] == triple[1]), None)
    if card is None:
        return {"status": "no_editorial_definition", "definition": None}, {
            "examples": [],
            "counterexamples": [],
            "assertion_readings": [],
        }
    matched = [row for row in card["examples"] if relation_key(row) == triple]
    cases = {
        "examples": card["examples"],
        "counterexamples": card["counterexamples"],
        "assertion_readings": matched,
    }
    header = {
        "status": "assertion_reviewed" if matched else "predicate_reviewed_only",
        "reviewed_at_revision": registry["reviewed_at_revision"],
        "definition": {key: value for key, value in card.items() if key not in cases},
        "counts": {name: len(rows) for name, rows in cases.items()},
    }
    return header, cases


def predicate_graph(bundle):
    """Serialize annotations separately from RDF schema axioms and factual assertions."""
    validate_registry(bundle)
    registry = bundle["model"]["predicate_registry"]
    domain, topic = bundle["domain_id"], bundle["topic_id"]

    def iri(*parts):
        return URIRef(rdf_iri(domain, topic, *parts))

    def editorial(*parts):
        return iri("predicate-registry", str(bundle["analysis_revision"]), *parts)

    graph = Graph()
    scope = editorial()
    for p, v in (
        (KC.domainId, domain),
        (KC.topicId, topic),
        (KC.analysisRevision, bundle["analysis_revision"]),
        (KC.reviewedAtRevision, registry["reviewed_at_revision"]),
    ):
        graph.add((scope, p, Literal(v)))
    graph.add((scope, RDF.type, KC.PredicateRegistry))
    text_fields = {
        "label": SKOS.prefLabel,
        "definition": SKOS.definition,
        "scope": SKOS.scopeNote,
        "forward_reading": KC.forwardReading,
        "reverse_reading": KC.reverseReading,
        "subject_role": KC.subjectRole,
        "object_role": KC.objectRole,
        "modality": KC.modality,
    }
    for card in registry["definitions"]:
        entry = editorial(card["predicate"])
        graph.add((scope, KC.definition, entry))
        graph.add((entry, RDF.type, KC.EditorialPredicateDefinition))
        graph.add((entry, KC.describesPredicate, iri("relation", card["predicate"])))
        for key, predicate in text_fields.items():
            graph.add((entry, predicate, Literal(card[key], lang="en")))
        for name, link in (("examples", KC.example), ("counterexamples", KC.counterexample)):
            for i, example in enumerate(card[name]):
                record = editorial(card["predicate"], name, str(i))
                witness = example["witness"]
                origin, predicate, target = relation_key(example)
                graph.add((entry, link, record))
                graph.add((record, RDF.type, RDF.Statement))
                graph.add((record, RDF.subject, iri("canonical", origin)))
                graph.add((record, RDF.predicate, iri("relation", predicate)))
                graph.add((record, RDF.object, iri("canonical", target)))
                graph.add((record, SKOS.note, Literal(example["interpretation"], lang="en")))
                graph.add(
                    (record, PROV.wasDerivedFrom, iri("edge", witness["source_id"], *relation_key(witness)))
                )
                graph.add((record, KC.sourceId, Literal(witness["source_id"])))
                graph.add((record, KC.sha256, Literal(witness["sha256"])))
                graph.add((record, KC.locator, Literal(witness["locator"])))
                graph.add((record, KC.quote, Literal(witness["quote"])))
    return graph
