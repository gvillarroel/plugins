"""Portable, locally validated RDF and source ontologies for one reviewed topic revision."""

import csv
import hashlib
import json
from io import BytesIO, StringIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pyshacl import validate
from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.namespace import OWL, PROV, RDFS, SKOS

from . import domains
from .domain_ontology import (
    SourceGraph, _check_quotes, _corpus_changes, _inventory, _pattern_detail, _source_citation_counts,
    current_ontology_models,
)
from .domain_predicate_notes import predicate_graph
from .domain_rdf_graph import rdf_iri
from .domain_schema_review import (
    PUBLICATION_POLICY,
    publication_review,
    published_schema_model,
    relation_key,
    schema_audit,
)
from .domain_specimens import validate_specimens

KC = Namespace("urn:knowledge-catalog:vocabulary:")
PREFIX = "PREFIX kc: <urn:knowledge-catalog:vocabulary:>\n"
QUERIES = {
    "source-coverage": "SELECT ?source ?status WHERE { ?source a kc:SourceOntology ; kc:status ?status } ORDER BY ?source",
    "aligned-terms": "SELECT ?local ?canonical ?match WHERE { ?a a kc:Alignment ; kc:local ?local ; kc:canonical ?canonical ; kc:match ?match } ORDER BY ?canonical ?local",
    "subject-evidence": """SELECT ?subject ?canonical ?state ?scope ?source WHERE {
        ?o a kc:Observation ; kc:subject ?subject ; kc:local ?local ; kc:state ?state ; kc:qualifier ?scope ; kc:source ?source .
        ?a a kc:Alignment ; kc:local ?local ; kc:canonical ?canonical ; kc:match ?match .
        FILTER (?match IN ("exact","equivalent"))
    } ORDER BY ?subject ?canonical ?state""",
}
SHAPES = """@prefix kc: <urn:knowledge-catalog:vocabulary:> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
kc:EvidenceShape a sh:NodeShape ; sh:targetClass kc:LocalConcept, kc:LocalRelation, kc:Observation ;
  sh:property [ sh:path kc:source ; sh:minCount 1 ; sh:maxCount 1 ; sh:class kc:SourceOntology ] ;
  sh:property [ sh:path kc:locator ; sh:minCount 1 ; sh:minLength 1 ] ;
  sh:property [ sh:path kc:quote ; sh:minCount 1 ; sh:minLength 1 ] .
kc:ObservationShape a sh:NodeShape ; sh:targetClass kc:Observation ;
  sh:property [ sh:path kc:state ; sh:minCount 1 ; sh:in ("present" "conditional" "absent") ] ;
  sh:property [ sh:path kc:subject ; sh:minCount 1 ; sh:class kc:Subject ] ;
  sh:property [ sh:path kc:local ; sh:minCount 1 ; sh:class kc:LocalConcept ] .
kc:AlignmentShape a sh:NodeShape ; sh:targetClass kc:Alignment ;
  sh:property [ sh:path kc:local ; sh:minCount 1 ; sh:class kc:LocalConcept ] ;
  sh:property [ sh:path kc:canonical ; sh:minCount 1 ; sh:class kc:CanonicalConcept ] ;
  sh:property [ sh:path kc:rationale ; sh:minCount 1 ; sh:minLength 1 ] .
"""


def _json(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _rdf(bundle, *, publication=None):
    model = bundle["model"]

    def iri(*parts):
        return URIRef(rdf_iri(bundle["domain_id"], bundle["topic_id"], *parts))

    terminology, data = Graph(), Graph()
    projected = published_schema_model(bundle, publication=publication)
    schema_terms = {c["id"] for c in projected["concepts"]}
    schema_edges = {relation_key(e) for e in projected["relations"]}
    review = model.get("schema_review") or {}
    roles = {c["id"]: c["role"] for c in review.get("concepts", [])}
    scheme = iri("domain-ontology")
    scoped_scheme = iri("scoped-vocabulary")
    terminology.add((scheme, RDF.type, OWL.Ontology))
    terminology.add((scheme, RDF.type, SKOS.ConceptScheme))
    terminology.add((scheme, OWL.versionInfo, Literal(bundle["analysis_revision"])))
    terminology.add((scheme, RDFS.label, Literal(model["title"])))
    for c in model["concepts"]:
        node = iri("canonical", c["id"])
        graph = terminology if c["id"] in schema_terms else data
        in_scheme = scheme if c["id"] in schema_terms else scoped_scheme
        if in_scheme == scoped_scheme:
            data.add((scoped_scheme, RDF.type, SKOS.ConceptScheme))
            graph.add(
                (
                    node,
                    RDF.type,
                    {"specimen": KC.SpecimenTerm, "observation": KC.ScopedObservationConcept}.get(
                        roles.get(c["id"]), KC.WorkingConcept
                    ),
                )
            )
        for p, value in (
            (RDF.type, SKOS.Concept),
            (RDF.type, KC.CanonicalConcept),
            (SKOS.inScheme, in_scheme),
            (SKOS.prefLabel, Literal(c["label"])),
            (SKOS.definition, Literal(c["definition"])),
        ):
            graph.add((node, p, value))
    for group in projected.get("report_groups", []):
        collection = iri("report-group", group["id"])
        terminology.add((collection, RDF.type, SKOS.Collection))
        terminology.add((collection, SKOS.prefLabel, Literal(group["label"])))
        terminology.add((collection, SKOS.definition, Literal(group["definition"])))
        for key in group["concepts"]:
            terminology.add((collection, SKOS.member, iri("canonical", key)))
    for subject in bundle["subjects"]:
        term = iri("subject", subject["id"])
        data.add((term, RDF.type, KC.Subject))
        data.add((term, RDFS.label, Literal(subject["label"])))

    def cite(node, source, statement):
        data.add((node, KC.source, source))
        data.add((node, KC.locator, Literal(statement["locator"])))
        data.add((node, KC.quote, Literal(statement["quote"])))

    native_graphs = {}
    for s in bundle["sources"]:
        sid = s["source_id"]
        source = iri("source", sid)
        data.add((source, RDF.type, KC.SourceOntology))
        data.add((source, RDF.type, SKOS.ConceptScheme))
        for key in ("title", "url", "sha256", "status", "note"):
            if s.get(key):
                data.add((source, KC[key], Literal(s[key])))
        for c in s["concepts"]:
            node = iri("local", sid, c["id"])
            data.add((node, RDF.type, KC.LocalConcept))
            data.add((node, RDF.type, SKOS.Concept))
            data.add((node, SKOS.inScheme, source))
            data.add((node, SKOS.prefLabel, Literal(c["label"])))
            data.add((node, SKOS.definition, Literal(c["definition"])))
            cite(node, source, c)
        for e in s["relations"]:
            node = iri("edge", sid, e["from_id"], e["predicate"], e["to_id"])
            data.add((node, RDF.type, KC.LocalRelation))
            data.add((node, KC.origin, iri("local", sid, e["from_id"])))
            data.add((node, KC.target, iri("local", sid, e["to_id"])))
            data.add((node, KC.predicate, Literal(e["predicate"])))
            data.add(
                (
                    iri("local", sid, e["from_id"]),
                    iri("relation", e["predicate"]),
                    iri("local", sid, e["to_id"]),
                )
            )
            cite(node, source, e)
        for n, o in enumerate(s["observations"]):
            node = iri("observation", sid, n)
            data.add((node, RDF.type, KC.Observation))
            data.add((node, KC.subject, iri("subject", o["subject_id"])))
            data.add((node, KC.local, iri("local", sid, o["local_id"])))
            data.add((node, KC.state, Literal(o["state"])))
            data.add((node, KC.qualifier, Literal(o.get("qualifier", ""))))
            cite(node, source, o)
        native = Graph()
        for member in [
            source,
            *data.subjects(KC.source, source),
            *(iri("subject", k) for k in {o["subject_id"] for o in s["observations"]}),
        ]:
            for triple in data.triples((member, None, None)):
                native.add(triple)
        native_graphs[f"source-rdf/{sid}.ttl"] = native
    for m in model["mappings"]:
        node = iri("alignment", m["source_id"], m["local_id"], m["canonical_id"])
        data.add((node, RDF.type, KC.Alignment))
        data.add((node, KC.local, iri("local", m["source_id"], m["local_id"])))
        data.add((node, KC.canonical, iri("canonical", m["canonical_id"])))
        data.add((node, KC.match, Literal(m["match"])))
        data.add((node, KC.rationale, Literal(m["rationale"])))
    for e in model["relations"]:
        node = iri("canonical-edge", e["from_id"], e["predicate"], e["to_id"])
        is_schema = relation_key(e) in schema_edges
        graph = terminology if is_schema else data
        graph.add((node, RDF.type, KC.DomainRelation if is_schema else KC.ScopedRelation))
        graph.add((node, KC.origin, iri("canonical", e["from_id"])))
        graph.add((node, KC.target, iri("canonical", e["to_id"])))
        graph.add((node, KC.predicate, Literal(e["predicate"])))
        if is_schema:
            graph.add(
                (
                    iri("canonical", e["from_id"]),
                    iri("relation", e["predicate"]),
                    iri("canonical", e["to_id"]),
                )
            )
        for witness in e["evidence"]:
            data.add(
                (
                    node,
                    PROV.wasDerivedFrom,
                    iri(
                        "edge",
                        witness["source_id"],
                        witness["from_id"],
                        witness["predicate"],
                        witness["to_id"],
                    ),
                )
            )
    return terminology, data, native_graphs


def _table(columns, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def _verified_sources(conn, domain_id, sources, include_documents):
    coverage, documents = [], []
    for source in sources:
        graph = SourceGraph.model_validate({key: source[key] for key in SourceGraph.model_fields if key in source})
        record = {key: source[key] for key in ("source_id", "title", "status", "note", "sha256")}
        record.update(passage_count=None, cited_passage_count=None, citations_by_kind=None)
        if graph.sha256:
            doc, passages = _check_quotes(conn, domain_id, graph)
            if (source["url"], source["passage_count"]) != (doc["url"], len(passages)):
                raise ValueError("The pinned ontology source metadata differs from its document.")
            record["passage_count"] = len(passages)
            if graph.status in {"analyzed", "no_evidence"}:
                record.update(_source_citation_counts(source))
                if include_documents:
                    documents.append({"domain_id": domain_id, "source_id": graph.source_id,
                                      "sha256": graph.sha256, "passages": passages})
        coverage.append(record)
    return coverage, documents


def build_ontology_bundle(store, domain_id, topic_id, expected_revision, include_documents=False):
    data, _ = export_ontology_bundle(store, domain_id, topic_id, expected_revision, include_documents)
    return data


def export_ontology_bundle(store, domain_id, topic_id, expected_revision, include_documents=False, *, google_snapshot=None):
    """Build one export and its receipt from the same domain revision and topic analysis."""
    if not isinstance(include_documents, bool):
        raise ValueError("include_documents must be true or false.")
    with store._transaction() as conn:
        domains._revision(store._summary(conn, domain_id), expected_revision)
        study = current_ontology_models(conn, domain_id).get(topic_id)
        if not study:
            raise ValueError("Apply a reviewed ontology for this domain and topic before exporting it.")
        changes = _corpus_changes(study["sources"], _inventory(conn, domain_id))
        coverage, captures = _verified_sources(conn, domain_id, study["sources"], include_documents)
    files = {"analysis.json": _json(study), "domain-model.json": _json(study["model"])}
    files["source-coverage.json"] = _json({"domain_id": domain_id, "topic_id": topic_id,
                                          "domain_revision": expected_revision, "analysis_revision": study["analysis_revision"],
                                          "sources": coverage})
    annotation_files = ()
    if study["model"].get("predicate_registry"):
        notes = predicate_graph(study)
        files["predicate-notes.ttl"] = ("\n".join(sorted(notes.serialize(format="nt").splitlines())) + "\n").encode()
        annotation_files = ("predicate-notes.ttl",)
    publication = publication_review(study)
    if publication["status"] == "failed":
        raise ValueError("The publication review found an unresolved schema relation witness.")
    files["publication-review.json"] = _json(publication)
    if study["model"].get("schema_review") is not None:
        audit = schema_audit(study)
        if audit["status"] != "passed":
            raise ValueError("The schema review no longer validates against the pinned analysis.")
        files["schema-review.json"] = _json(study["model"]["schema_review"])
        files["schema-validation.json"] = _json(
            {
                "domain_id": domain_id,
                "topic_id": topic_id,
                "analysis_revision": study["analysis_revision"],
                **audit,
            }
        )
    specimen_validation = validate_specimens(study, study["model"].get("specimen_cases", []))
    files["specimen-validation.json"] = _json(specimen_validation)
    ledger = []
    for source in study["sources"]:
        sid = source["source_id"]
        files[f"sources/{sid}.json"] = _json(source)
        for kind in ("concepts", "relations", "observations"):
            for row in source[kind]:
                label = row.get("label") or row.get("predicate") or row.get("local_id")
                ledger.append(
                    (
                        sid,
                        source["sha256"],
                        source["url"],
                        kind,
                        label,
                        row.get("subject_id", ""),
                        row.get("state", ""),
                        row.get("qualifier", ""),
                        row["locator"],
                        row["quote"],
                    )
                )
    files["evidence.csv"] = _table(
        (
            "source_id",
            "sha256",
            "url",
            "record_type",
            "term_or_predicate",
            "subject_id",
            "state",
            "qualifier",
            "locator",
            "quote",
        ),
        ledger,
    )
    cells = []
    for c in study["model"]["concepts"]:
        for cell in _pattern_detail(study, c["id"])["cells"]:
            cells.append(
                (
                    c["id"],
                    c["label"],
                    cell["subject_id"],
                    cell["subject_label"],
                    cell["state"],
                    len(cell["observations"]),
                    " | ".join(
                        dict.fromkeys(o["qualifier"] for o in cell["observations"] if o.get("qualifier"))
                    ),
                )
            )
    files["subject-comparison.csv"] = _table(
        ("concept_id", "concept", "subject_id", "subject", "state", "observations", "qualifiers"), cells
    )
    terminology, data, native_graphs = _rdf(study, publication=publication)
    graph = terminology + data
    shapes = Graph().parse(data=SHAPES, format="turtle")
    valid, checked, _ = validate(graph, shacl_graph=shapes, inference="none", advanced=False)
    if not valid:
        raise ValueError("The exported topic graphs failed local SHACL validation.")
    # Sorted N-Triples is valid Turtle. All data resources use stable IRIs.
    for name, g in (
        ("ontology.ttl", terminology),
        ("data.ttl", data),
        ("validation-report.ttl", to_canonical_graph(checked)),
        *native_graphs.items(),
    ):
        files[name] = ("\n".join(sorted(g.serialize(format="nt").splitlines())) + "\n").encode()
    files["shapes.ttl"] = SHAPES.encode()
    results = {}
    for name, query in QUERIES.items():
        files[f"queries/{name}.rq"] = (PREFIX + query + "\n").encode()
        results[name] = len(list(graph.query(PREFIX + query)))
    if results["source-coverage"] != len(study["sources"]) or results["aligned-terms"] != len(
        study["model"]["mappings"]
    ):
        raise ValueError(
            "The RDF projection does not cover the complete inventory and its alignment decisions."
        )
    files["validation.json"] = _json(
        {
            "shacl": "conformant",
            "inference": "none",
            "analysis_revision": study["analysis_revision"],
            "domain_revision_at_export": expected_revision,
            "publication_policy": PUBLICATION_POLICY,
            "changed_sources_since_analysis": changes,
            "graphs": ["data.ttl", "ontology.ttl"],
            "shapes": "shapes.ttl",
            "specimen_validation": {
                "status": specimen_validation["status"],
                "report": "specimen-validation.json",
            },
            "query_rows": results,
            "sha256": {
                name: hashlib.sha256(files[name]).hexdigest()
                for name in ("data.ttl", "ontology.ttl", "shapes.ttl", *annotation_files)
            },
        }
    )
    files["README.md"] = (
        f"# {study['model']['title']}\n\n{study['model']['scope']}\n\n"
        f"Domain `{domain_id}` · topic `{topic_id}` · analysis revision {study['analysis_revision']}. "
        f"At domain revision {expected_revision}, {len(changes)} source records have changed since analysis. "
        "The evidence refers to the pinned source versions.\n\n"
        "Each file in sources/ contains one source-local ontology or its recorded disposition. "
        "source-coverage.json lists every assigned source from this analysis. It identifies the captured "
        "version and counts its distinct passages cited by local concepts, relations and observations. "
        "The exporter verifies the document digest and each quotation at its locator, including in the compact ZIP. "
        "Null counts indicate an unassessed source. Uncited passages may warrant further review. "
        "Open the matching file in source-rdf/ to query that document's graph independently with RDF tools. "
        "Use evidence.csv to locate the original passage and version. domain-model.json includes competency "
        "questions, concept definitions, directed relations and the rationale for each alignment.\n\n"
        "specimen-validation.json records the expected and actual results of the curator's specimen cases "
        "for this pinned analysis. An untested suite has no authored expectations. In a Knowledge Catalog "
        "runtime, run `kc-check-specimens TOPIC.zip` to replay the cases against the exported Turtle. "
        "Add `--cases FILE.json` to run independently supplied expectations for this domain and topic.\n\n"
        "Presence and explicit absence are assertions scoped to a product and source. Conditional assertions "
        "retain their prerequisites. A missing assertion is unknown. Related terms retain distinct identities.\n\n"
        "ontology.ttl contains the canonical vocabulary and directed relations. data.ttl contains the "
        "source vocabularies, alignments and qualified evidence. Load both for the SPARQL queries. "
        "SHACL validation uses these two local graphs with no inference or remote imports. "
        "Mapping decisions are editorial. The export asserts no OWL class equivalence or disjointness.\n"
    ).encode()
    if "schema_review" in study["model"]:
        files["README.md"] += (
            b"\nontology.ttl projects the reviewed reusable schema. data.ttl contains the separately typed specimen "
            b"and observation terms and reified scoped relations, linked to original source evidence. "
            b"schema-review.json records the classification and rationale for every aligned term and relation. "
            b"schema-validation.json records the validation status and coverage.\n"
            b"publication-review.json lists reviewed working terms withheld from the published graph, with "
            b"their source alignments. A published class has a witnessed relation to a different published "
            b"class. Working terms and their evidence remain available in data.ttl and analysis.json.\n"
        )
    buf = BytesIO()
    if annotation_files:
        files["README.md"] += (
            b"\npredicate-notes.ttl contains the editorial reading of reviewed predicates, including "
            b"direction, modality, examples, contrasting assertions and their pinned witnesses. "
            b"Read these annotations in the scope of the identified topic revision.\n"
        )
    if google_snapshot is not None:
        if (google_snapshot["domain_id"], google_snapshot["revision"]) != (domain_id, expected_revision):
            raise ValueError("The Google snapshot belongs to a different domain or revision.")
        # Keep the downloadable receipt stable when a later workspace edit advances the local revision.
        files["google-snapshot.json"] = _json({k: v for k, v in google_snapshot.items()
                                              if k not in {"local_revision", "newer_local_revision"}})
        files["README.md"] += (
            b"\n## Google source\n\n"
            b"google-snapshot.json identifies the verified project, location, domain and revision. "
            b"Its row_sha256 identifies the editorial ledger. validation.json identifies the exported RDF graphs.\n"
        )
    if include_documents:
        files["captured-documents.json"] = _json(captures)
        files["README.md"] += (
            b"\n## Full captured source documents\n\n"
            b"captured-documents.json contains the complete saved passages of each analyzed or no-evidence "
            b"source at the version used in this topic analysis. Each entry gives the domain ID, source ID, "
            b"SHA-256 and ordered locator/text pairs. Mirrored sources retain separate identities.\n\n"
            b"Replay a separately authored question suite with the kc-extract-ontologies skill: "
            b"`python scripts/check_catalog_questions.py TOPIC-with-documents.zip CASES.json`. "
            b"The checker reads the embedded passages. This archive contains full source text.\n"
        )
    with ZipFile(buf, "w") as z:
        for path, content in sorted(files.items()):
            z.writestr(ZipInfo(path), content, compress_type=ZIP_DEFLATED)
    data = buf.getvalue()
    suffix = "ontologies-with-documents" if include_documents else "ontologies"
    return data, {"domain_id": domain_id, "topic_id": topic_id, "revision": expected_revision,
                  "analysis_revision": study["analysis_revision"], "includes_documents": include_documents,
                  "source_coverage": {"file": "source-coverage.json", "assigned_sources": len(coverage),
                                      "verified_documents": sum(c["passage_count"] is not None for c in coverage)},
                  "filename": f"{domain_id}-{topic_id}-r{expected_revision}-{suffix}.zip",
                  "content_type": "application/zip", "size_bytes": len(data)}
