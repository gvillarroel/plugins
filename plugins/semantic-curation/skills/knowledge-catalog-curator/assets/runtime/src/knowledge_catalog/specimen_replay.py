"""Run a topic's curated specimen cases offline against its exported RDF graphs."""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

from rdflib import RDF, RDFS, Graph, Literal, URIRef
from rdflib.exceptions import ParserError, UniquenessError
from rdflib.namespace import OWL, SKOS

from .domain_ontology_bundle import KC
from .domain_rdf_graph import rdf_iri
from .domain_specimens import validate_specimens


def _literal(graph, node, prop, *, optional=False):
    values = list(graph.objects(node, prop))
    if optional and not values:
        return None
    if len(values) != 1 or not isinstance(values[0], Literal):
        raise ValueError(f"Expected one literal {prop} on {node}.")
    return str(values[0])


def _bundle_from_rdf(terminology, data, domain_id, topic_id, revision):
    """Recover specimen identities, scoped assertions and alignment decisions from Turtle."""

    def identifier(node, kind, segments=1):
        prefix = rdf_iri(domain_id, topic_id, kind) + ":"
        if not isinstance(node, URIRef) or not str(node).startswith(prefix):
            raise ValueError(f"Unexpected {kind} IRI for this domain and topic: {node}")
        parts = [unquote(s) for s in str(node)[len(prefix) :].split(":")]
        if len(parts) != segments or not all(parts):
            raise ValueError(f"Invalid {kind} identifier: {node}")
        return parts

    scheme = URIRef(rdf_iri(domain_id, topic_id, "domain-ontology"))
    if (scheme, RDF.type, OWL.Ontology) not in terminology or _literal(
        terminology, scheme, OWL.versionInfo
    ) != str(revision):
        raise ValueError("The ontology belongs to a different domain, topic or analysis revision.")
    concepts = []
    scoped_scheme = URIRef(rdf_iri(domain_id, topic_id, "scoped-vocabulary"))
    for graph, owner in ((terminology, scheme), (data, scoped_scheme)):
        for node in sorted(graph.subjects(RDF.type, KC.CanonicalConcept)):
            if (node, SKOS.inScheme, owner) not in graph:
                raise ValueError(f"Canonical concept outside the selected scheme: {node}")
            concepts.append(
                {"id": identifier(node, "canonical")[0], "label": _literal(graph, node, SKOS.prefLabel)}
            )
    if len({c["id"] for c in concepts}) != len(concepts):
        raise ValueError("A canonical concept cannot belong to both the domain schema and scoped vocabulary.")
    subjects = [
        {"id": identifier(node, "subject")[0], "label": _literal(data, node, RDFS.label)}
        for node in sorted(data.subjects(RDF.type, KC.Subject))
    ]
    sources = {}
    for node in sorted(data.subjects(RDF.type, KC.SourceOntology)):
        (sid,) = identifier(node, "source")
        sources[sid] = {
            "source_id": sid,
            "title": _literal(data, node, KC.title),
            "url": _literal(data, node, KC.url, optional=True),
            "sha256": _literal(data, node, KC.sha256, optional=True),
            "status": _literal(data, node, KC.status),
            "concepts": [],
            "observations": [],
        }
    local_nodes = set(data.subjects(RDF.type, KC.LocalConcept))
    for node in sorted(local_nodes):
        sid, local = identifier(node, "local", 2)
        if sid not in sources or data.value(node, KC.source, any=False) != URIRef(
            rdf_iri(domain_id, topic_id, "source", sid)
        ):
            raise ValueError(f"Local concept has a different source: {node}")
        sources[sid]["concepts"].append(
            {
                "id": local,
                "label": _literal(data, node, SKOS.prefLabel),
                "definition": _literal(data, node, SKOS.definition),
                "locator": _literal(data, node, KC.locator),
                "quote": _literal(data, node, KC.quote),
            }
        )
    mappings = []
    canonical_ids = {c["id"] for c in concepts}
    for node in sorted(data.subjects(RDF.type, KC.Alignment)):
        local_node = data.value(node, KC.local, any=False)
        sid, local = identifier(local_node, "local", 2)
        (canon,) = identifier(data.value(node, KC.canonical, any=False), "canonical")
        if local_node not in local_nodes or canon not in canonical_ids:
            raise ValueError(f"Alignment references an undeclared concept: {node}")
        mappings.append(
            {
                "source_id": sid,
                "local_id": local,
                "canonical_id": canon,
                "match": _literal(data, node, KC.match),
            }
        )
    subject_ids = {s["id"] for s in subjects}
    for node in sorted(data.subjects(RDF.type, KC.Observation)):
        (sid,) = identifier(data.value(node, KC.source, any=False), "source")
        local_node = data.value(node, KC.local, any=False)
        owner, local = identifier(local_node, "local", 2)
        (subject,) = identifier(data.value(node, KC.subject, any=False), "subject")
        if owner != sid or local_node not in local_nodes or subject not in subject_ids:
            raise ValueError(f"Observation has an unknown subject or mismatched local concept: {node}")
        state = _literal(data, node, KC.state)
        if state not in {"present", "absent", "conditional"}:
            raise ValueError(f"Invalid asserted observation state: {state}")
        sources[sid]["observations"].append(
            {
                "subject_id": subject,
                "local_id": local,
                "state": state,
                "qualifier": _literal(data, node, KC.qualifier),
                "locator": _literal(data, node, KC.locator),
                "quote": _literal(data, node, KC.quote),
            }
        )
    return {
        "domain_id": domain_id,
        "topic_id": topic_id,
        "analysis_revision": revision,
        "subjects": subjects,
        "patterns": concepts,
        "model": {"concepts": concepts, "mappings": mappings},
        "sources": list(sources.values()),
    }


def replay_specimens(archive, suite=None):
    """Use the archived expectations, or a separately authored suite pinned to the same topic."""
    with ZipFile(archive) as z:
        analysis = json.loads(z.read("analysis.json"))
        domain, topic, revision = (analysis[k] for k in ("domain_id", "topic_id", "analysis_revision"))
        if suite is None:
            cases = json.loads(z.read("domain-model.json")).get("specimen_cases", [])
        else:
            if not isinstance(suite, dict) or (suite.get("domain_id"), suite.get("topic_id")) != (
                domain,
                topic,
            ):
                raise ValueError(
                    "The supplied case suite must name the same domain_id and topic_id as the archive."
                )
            cases = suite["specimen_cases"]
        terminology, data = [
            Graph().parse(data=z.read(name), format="turtle") for name in ("ontology.ttl", "data.ttl")
        ]
    return validate_specimens(_bundle_from_rdf(terminology, data, domain, topic, revision), cases)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Knowledge Catalog topic ZIP")
    parser.add_argument(
        "--cases", type=Path, help="JSON object with domain_id, topic_id and independent specimen_cases"
    )
    args = parser.parse_args(argv)
    try:
        suite = json.loads(args.cases.read_bytes()) if args.cases else None
        report = replay_specimens(args.archive, suite)
    except (ValueError, KeyError, OSError, BadZipFile, ParserError, SyntaxError, UniquenessError) as exc:
        print(f"Could not verify this archive: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return {"passed": 0, "failed": 1, "untested": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
