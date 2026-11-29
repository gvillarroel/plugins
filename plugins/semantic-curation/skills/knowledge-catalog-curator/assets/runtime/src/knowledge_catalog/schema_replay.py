"""Check a topic archive's exported ontology against its reviewed schema decisions."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from rdflib import RDF, Graph, Literal, URIRef
from rdflib.exceptions import ParserError
from rdflib.namespace import OWL, PROV, RDFS, SKOS

from .domain_ontology import PredicateRegistry
from .domain_ontology_bundle import KC
from .domain_predicate_notes import predicate_graph
from .domain_rdf_graph import rdf_iri
from .domain_schema_review import (
    PUBLICATION_POLICY,
    publication_review,
    publication_summary,
    published_schema_model,
    relation_key,
    schema_audit,
    schema_model,
    source_relation_witnesses,
)


def _rdf_witness_matches(data, iri, witness, ref, edge, local):
    """A reification, the underlying local triple and both identity mappings must agree."""
    sid = ref["source_id"]
    src = iri("source", sid)
    origin, target = (iri("local", sid, ref[k]) for k in ("from_id", "to_id"))
    facts = {
        (witness, RDF.type, KC.LocalRelation),
        (src, RDF.type, KC.SourceOntology),
        (origin, iri("relation", ref["predicate"]), target),
    }
    if any(triple not in data for triple in facts):
        return False
    fields = [
        (src, KC.sha256, Literal(local["sha256"])),
        (witness, KC.source, src),
        (witness, KC.locator, Literal(local["locator"])),
        (witness, KC.quote, Literal(local["quote"])),
        (witness, KC.origin, origin),
        (witness, KC.target, target),
        (witness, KC.predicate, Literal(ref["predicate"])),
    ]
    for key in ("from_id", "to_id"):
        alignment = iri("alignment", sid, ref[key], edge[key])
        if (alignment, RDF.type, KC.Alignment) not in data or set(data.objects(alignment, KC.match)) not in (
            {Literal("exact")},
            {Literal("equivalent")},
        ):
            return False
        fields.extend(
            [
                (alignment, KC.local, iri("local", sid, ref[key])),
                (alignment, KC.canonical, iri("canonical", edge[key])),
            ]
        )
    return all(set(data.objects(node, prop)) == {value} for node, prop, value in fields)


def validate_archive(archive, *, aliases=(), require_connected=False):
    """Recompute the editorial gate, then inspect the graph that a consuming RDF tool loads."""
    with ZipFile(archive) as z:
        bundle = json.loads(z.read("analysis.json"))
        graph = Graph().parse(data=z.read("ontology.ttl"), format="turtle")
        names = set(z.namelist())
        publication = (
            json.loads(z.read("publication-review.json")) if "publication-review.json" in names else None
        )
        validation = json.loads(z.read("validation.json")) if "validation.json" in names else {}
        notes_file = z.read("predicate-notes.ttl") if "predicate-notes.ttl" in names else None
        marked = (
            "schema_publication" in bundle
            or "publication-review.json" in names
            or "publication_policy" in validation
        )
        connected = marked or require_connected
        data = Graph()
        if connected and "data.ttl" in names:
            data.parse(data=z.read("data.ttl"), format="turtle")
    audit = schema_audit(bundle, aliases=aliases)
    report = {
        "domain_id": bundle["domain_id"],
        "topic_id": bundle["topic_id"],
        "analysis_revision": bundle["analysis_revision"],
        "publication_policy": PUBLICATION_POLICY if connected else "historical",
        **audit,
    }
    if audit["status"] != "passed":
        return report
    registry = bundle["model"].get("predicate_registry")
    note_digest = validation.get("sha256", {}).get("predicate-notes.ttl")
    if registry is not None or notes_file is not None or note_digest is not None:
        try:
            if notes_file is None or registry is None:
                raise ValueError("The editorial model and RDF notes must be present together.")
            PredicateRegistry.model_validate(registry)
            if hashlib.sha256(notes_file).hexdigest() != note_digest:
                raise ValueError("The editorial RDF checksum differs from the export manifest.")
            if set(Graph().parse(data=notes_file, format="turtle")) != set(predicate_graph(bundle)):
                raise ValueError("The editorial RDF differs from the reviewed directions and witnesses.")
        except (ValueError, KeyError, TypeError, ParserError) as error:
            report["rows"].append({"kind": "predicate_registry", "code": "invalid", "id": str(error)})
    reviewed = publication_review(bundle) if connected else None
    model = published_schema_model(bundle, publication=reviewed) if connected else schema_model(bundle)

    def iri(*parts):
        return URIRef(rdf_iri(bundle["domain_id"], bundle["topic_id"], *parts))

    def compare(kind, actual, expected):
        for code, difference in (("unexpected", actual - expected), ("missing", expected - actual)):
            for value in sorted(difference, key=str):
                report["rows"].append({"kind": kind, "code": code, "id": str(value)})

    expected_nodes = {iri("canonical", c["id"]) for c in model["concepts"]}
    expected_edges = {
        (iri("canonical", r["from_id"]), iri("relation", r["predicate"]), iri("canonical", r["to_id"]))
        for r in model["relations"]
    }
    compare("rdf_concept", set(graph.subjects(RDF.type, KC.CanonicalConcept)), expected_nodes)
    compare("rdf_term", set(graph.subjects(RDF.type, SKOS.Concept)), expected_nodes)
    group_members = {
        (iri("report-group", group["id"]), iri("canonical", concept))
        for group in model.get("report_groups", [])
        for concept in group["concepts"]
    }
    compare("rdf_group_membership", set(graph.subject_objects(SKOS.member)), group_members)
    groups = {iri("report-group", g["id"]): g for g in model.get("report_groups", [])}
    compare("rdf_group", set(graph.subjects(RDF.type, SKOS.Collection)), set(groups))
    for prop, field in ((SKOS.prefLabel, "label"), (SKOS.definition, "definition")):
        compare(
            f"rdf_group_{field}",
            {(n, v) for n in groups for v in graph.objects(n, prop)},
            {(n, Literal(g[field])) for n, g in groups.items()},
        )
    statements = {
        iri("canonical-edge", r["from_id"], r["predicate"], r["to_id"]): r for r in model["relations"]
    }
    compare("rdf_statement", set(graph.subjects(RDF.type, KC.DomainRelation)), set(statements))
    for prop, field in ((KC.origin, "from_id"), (KC.predicate, "predicate"), (KC.target, "to_id")):
        compare(
            f"rdf_statement_{field}",
            set(graph.subject_objects(prop)),
            {
                (n, Literal(r[field]) if prop == KC.predicate else iri("canonical", r[field]))
                for n, r in statements.items()
            },
        )
    concept_prefix = str(iri("canonical")) + ":"
    mentioned = {
        node
        for triple in graph
        for node in triple
        if isinstance(node, URIRef) and str(node).startswith(concept_prefix)
    }
    compare("rdf_concept_reference", mentioned, expected_nodes)
    relation_prefix = str(iri("relation")) + ":"
    compare(
        "rdf_relation", {tuple(t) for t in graph if str(t[1]).startswith(relation_prefix)}, expected_edges
    )
    compare(
        "rdf_label",
        {(n, label) for n in expected_nodes for label in graph.objects(n, SKOS.prefLabel)},
        {(iri("canonical", c["id"]), Literal(c["label"])) for c in model["concepts"]},
    )
    compare(
        "rdf_definition",
        {(n, v) for n in expected_nodes for v in graph.objects(n, SKOS.definition)},
        {(iri("canonical", c["id"]), Literal(c["definition"])) for c in model["concepts"]},
    )
    for concrete_type in (
        KC.Subject,
        KC.ScopedRelation,
        KC.Observation,
        KC.LocalConcept,
        OWL.NamedIndividual,
        KC.WorkingConcept,
    ):
        compare("rdf_specimen_data", set(graph.subjects(RDF.type, concrete_type)), set())
    if connected:
        if marked and (publication != reviewed or validation.get("publication_policy") != PUBLICATION_POLICY):
            report["rows"].append(
                {"kind": "publication_review", "code": "inconsistent", "id": "publication-review.json"}
            )
        if "schema_publication" in bundle and bundle["schema_publication"] != publication_summary(
            bundle, publication=reviewed
        ):
            report["rows"].append(
                {"kind": "publication_review", "code": "inconsistent", "id": "analysis.json"}
            )
        if reviewed["status"] != "passed":
            report["rows"].append(
                {"kind": "publication_review", "code": "unverified", "id": "schema relations"}
            )
        for class_type in (OWL.Class, RDFS.Class):
            for n in set(graph.subjects(RDF.type, class_type)) - expected_nodes:
                report["rows"].append({"kind": "rdf_class", "code": "unexpected", "id": str(n)})
        graph_iris = {v for triple in graph for v in triple if isinstance(v, URIRef)}
        for kind, wanted in (("report-group", set(groups)), ("canonical-edge", set(statements))):
            prefix = str(iri(kind)) + ":"
            compare(f"rdf_{kind}_reference", {v for v in graph_iris if str(v).startswith(prefix)}, wanted)
        for node in reviewed["withheld_concepts"]:
            resource = iri("canonical", node["id"])
            if marked and (resource, RDF.type, KC.WorkingConcept) not in data:
                report["rows"].append({"kind": "working_term", "code": "missing", "id": node["id"]})
        witnesses = source_relation_witnesses(bundle)
        neighbors = set()
        for n, edge in statements.items():
            valid = True
            refs = {iri("edge", r["source_id"], *relation_key(r)): r for r in edge["evidence"]}
            actual = set(data.objects(n, PROV.wasDerivedFrom))
            compare("rdf_provenance", {(n, w) for w in actual}, {(n, w) for w in refs})
            for w, ref in refs.items():
                local = witnesses[ref["source_id"], *relation_key(ref)]
                if w not in actual or not _rdf_witness_matches(data, iri, w, ref, edge, local):
                    valid = False
                    report["rows"].append({"kind": "rdf_witness", "code": "unresolved", "id": str(w)})
            a, p, b = relation_key(edge)
            a, b = iri("canonical", a), iri("canonical", b)
            if valid and a != b and (a, iri("relation", p), b) in graph:
                neighbors.update((a, b))
        declared = set(graph.subjects(RDF.type, SKOS.Concept)) | set(
            graph.subjects(RDF.type, KC.CanonicalConcept)
        )
        for n in sorted(declared - neighbors, key=str):
            report["rows"].append({"kind": "rdf_connectivity", "code": "isolated", "id": str(n)})
        report["withheld_concepts"] = [c["id"] for c in reviewed["withheld_concepts"]]
    compare(
        "rdf_revision",
        set(graph.objects(iri("domain-ontology"), OWL.versionInfo)),
        {Literal(bundle["analysis_revision"])},
    )
    report["issue_count"] = len(report["rows"])
    if report["issue_count"]:
        report["status"] = "failed"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--require-connected",
        action="store_true",
        help="Apply the current connected-schema policy to a historical archive without rewriting it.",
    )
    parser.add_argument(
        "--alias", action="append", default=[], help="Additional specimen name to audit (repeatable)"
    )
    args = parser.parse_args(argv)
    try:
        report = validate_archive(args.archive, aliases=args.alias, require_connected=args.require_connected)
    except (ValueError, KeyError, OSError, BadZipFile, ParserError, SyntaxError) as exc:
        print(f"Could not validate the schema: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return {"passed": 0, "failed": 1, "unreviewed": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
