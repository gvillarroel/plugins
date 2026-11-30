# /// script
# requires-python = ">=3.11"
# dependencies = ["rdflib==7.6.0"]
# ///
"""Replay independently authored competency questions against one exported catalog topic."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote as iri_segment
from zipfile import ZipFile

from pyparsing import ParseResults
from rdflib import RDF, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, PROV, RDFS, SKOS
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue


def walk_query(value):
    if isinstance(value, CompValue):
        yield value.name
        parts = value.values()
    elif isinstance(value, (ParseResults, list, tuple)):
        parts = value
    else:
        return
    for part in parts:
        yield from walk_query(part)


def check_query(graph, query, expectation):
    """Run ASK or SELECT locally. SELECT compares distinct rows using RDF terms in N3."""
    tree = parseQuery(query)
    form = tree[1].name
    forbidden = {"ServiceGraphPattern", "DatasetClause", "Function"} & set(
        walk_query(tree)
    )
    if form not in {"AskQuery", "SelectQuery"} or forbidden:
        raise ValueError(
            "Use a local ASK or SELECT without SERVICE, FROM, or custom functions."
        )
    if form == "AskQuery":
        if type(expectation) is not bool:
            raise ValueError("An ASK expectation must be a boolean.")
        observed = graph.query(query, use_store_provided=False).askAnswer
        return observed == expectation, observed
    if not isinstance(expectation, dict) or set(expectation) != {"columns", "rows"}:
        raise ValueError(
            "A SELECT expectation needs columns and the exact set of distinct rows."
        )
    columns, rows = expectation["columns"], expectation["rows"]
    if (
        not isinstance(columns, list)
        or not columns
        or not all(isinstance(v, str) for v in columns)
    ):
        raise ValueError("Supply a non-empty list of SELECT columns.")
    if not isinstance(rows, list) or any(
        not isinstance(row, list)
        or len(row) != len(columns)
        or any(v is not None and not isinstance(v, str) for v in row)
        for row in rows
    ):
        raise ValueError(
            "Each expected SELECT row must have one N3 term or null per column."
        )
    wanted = {tuple(row) for row in rows}
    if len(wanted) != len(rows):
        raise ValueError("Expected SELECT rows must be unique.")
    result = graph.query(query, use_store_provided=False)
    names = [str(v) for v in result.vars]
    actual = {tuple(v.n3() if v is not None else None for v in row) for row in result}
    observed = {"columns": names, "rows": sorted(actual, key=repr)}
    if columns != names:
        observed["expected_columns"] = columns
        return False, observed
    if wanted != actual:
        observed["missing_rows"] = sorted(wanted - actual, key=repr)
        observed["unexpected_rows"] = sorted(actual - wanted, key=repr)
    return wanted == actual, observed


def captured_passages(bundle, raw, *, require_complete=False):
    """Build a locator index from captured text independently of the exported ledger."""
    pins = {s["source_id"]: s["sha256"] for s in bundle["sources"]}
    lookup = defaultdict(set)
    seen = set()
    for document in json.loads(raw):
        sid = document["source_id"]
        passages = document["passages"]
        body = "\n\n".join(row["text"] for row in passages).encode("utf-8")
        sha = hashlib.sha256(body).hexdigest()
        if (
            sid in seen
            or document["domain_id"] != bundle["domain_id"]
            or sha != document["sha256"]
            or sha != pins.get(sid)
        ):
            raise ValueError(
                f"Captured source {sid} does not match this topic and revision."
            )
        seen.add(sid)
        for passage in passages:
            key = sid, sha, passage["locator"]
            if key in lookup:
                raise ValueError(f"Duplicate passage locator in captured source {sid}.")
            lookup[key].add(passage["text"])
    if require_complete:
        assigned = {s["source_id"] for s in bundle["sources"] if s["status"] in {"analyzed", "no_evidence"}}
        if seen != assigned:
            raise ValueError("Archived documents differ from the analyzed and no-evidence sources in this topic.")
    return lookup


def load_predicate_notes(archive, bundle):
    """Load the editorial graph only when selected, bound to its own archived topic revision."""
    member = "predicate-notes.ttl"
    if archive.namelist().count(member) != 1:
        raise ValueError("Expected one predicate-notes.ttl for a predicate_notes question.")
    registry = bundle["model"].get("predicate_registry")
    if not registry or type(registry.get("reviewed_at_revision")) is not int:
        raise ValueError("The topic has no reviewed predicate registry.")
    graph = Graph().parse(data=archive.read(member), format="turtle")
    kc = Namespace("urn:knowledge-catalog:vocabulary:")
    domain, topic, revision = bundle["domain_id"], bundle["topic_id"], bundle["analysis_revision"]
    base = ":".join(iri_segment(str(part), safe="") for part in (domain, topic, "predicate-registry", revision))
    owner = URIRef("urn:knowledge-catalog:" + base)
    fields = ((kc.domainId, domain), (kc.topicId, topic), (kc.analysisRevision, revision),
              (kc.reviewedAtRevision, registry["reviewed_at_revision"]))
    if (set(graph.subjects(RDF.type, kc.PredicateRegistry)) != {owner}
            or any(set(graph.objects(owner, prop)) != {Literal(value)} for prop, value in fields)
            or any(n != owner and not str(n).startswith(str(owner) + ":") for n in graph.subjects())):
        raise ValueError("Predicate notes do not belong to this domain, topic and analysis revision.")
    return graph


def load_source_graph(archive, bundle, evidence_graph, source_id):
    """Read the archived source graph and check its owner, capture and statements."""
    matching = [s for s in bundle.get("sources", []) if s["source_id"] == source_id]
    if len(matching) != 1 or matching[0]["status"] != "analyzed" or not matching[0]["sha256"]:
        raise ValueError(f"Source {source_id} needs one analyzed captured document in this topic.")
    digest = matching[0]["sha256"]
    member = f"source-rdf/{source_id}.ttl"
    if archive.namelist().count(member) != 1:
        raise ValueError(f"Expected one archived RDF graph for source {source_id}.")
    graph = Graph().parse(data=archive.read(member), format="turtle")
    kc = Namespace("urn:knowledge-catalog:vocabulary:")
    parts = [bundle["domain_id"], bundle["topic_id"], "source", source_id]
    owner = URIRef("urn:knowledge-catalog:" + ":".join(iri_segment(part, safe="") for part in parts))
    if (set(graph.subjects(RDF.type, kc.SourceOntology)) != {owner}
            or set(graph.objects(owner, kc.sha256)) != {Literal(digest)}
            or set(graph.objects(owner, kc.status)) != {Literal("analyzed")}):
        raise ValueError(f"Source RDF does not match its domain, topic and capture: {source_id}.")
    members = {owner, *evidence_graph.subjects(kc.source, owner)}
    subjects = {s for node in members for s in evidence_graph.objects(node, kc.subject)}
    expected = {triple for node in members | subjects for triple in evidence_graph.triples((node, None, None))}
    if set(graph) != expected:
        raise ValueError(f"Source RDF differs from the scoped archived evidence for {source_id}.")
    local = set(graph.subjects(RDF.type, kc.LocalConcept))
    prefix = str(owner).rsplit(":source:", 1)[0]
    local_prefix = f"{prefix}:local:{iri_segment(source_id, safe='')}:"
    if any(not str(node).startswith(local_prefix) for node in local):
        raise ValueError(f"Local concept belongs to a different source: {source_id}.")
    for origin, predicate, target in graph:
        if predicate in {kc.origin, kc.target, kc.local} and target not in local:
            raise ValueError(f"Referenced concept is outside source {source_id}.")
        if str(predicate).startswith("urn:knowledge-catalog:") and not str(predicate).startswith(str(kc)):
            if not str(predicate).startswith(prefix + ":relation:") or origin not in local or target not in local:
                raise ValueError(f"Directed triple leaves the source graph for {source_id}.")
    return graph, digest


def verify_source_edges(graph, bundle, source, passages):
    """Compare directed RDF, its citation nodes and the assigned source model."""
    sid, digest = source["source_id"], source["sha256"]
    prefix = "urn:knowledge-catalog:" + ":".join(iri_segment(bundle[k], safe="") for k in ("domain_id", "topic_id")) + ":"
    kc = Namespace("urn:knowledge-catalog:vocabulary:")

    def iri(*parts):
        return URIRef(prefix + ":".join(iri_segment(part, safe="") for part in parts))

    edges, records = set(), set()
    for row in source["relations"]:
        start, verb, end = (row[key] for key in ("from_id", "predicate", "to_id"))
        origin, target = iri("local", sid, start), iri("local", sid, end)
        triple = origin, iri("relation", verb), target
        if triple in edges:
            raise ValueError(f"Duplicate declared source edge in {sid}: {triple}.")
        edges.add(triple)
        witness = iri("edge", sid, start, verb, end)
        records.add(witness)
        for prop, expected in ((kc.source, iri("source", sid)), (kc.origin, origin), (kc.predicate, Literal(verb)),
                               (kc.target, target), (kc.locator, Literal(row["locator"])), (kc.quote, Literal(row["quote"]))):
            if set(graph.objects(witness, prop)) != {expected}:
                raise ValueError(f"Source edge witness differs at {prop} for {sid}: {start} / {verb} / {end}.")
        if not row["quote"].strip() or not any(row["quote"] in p for p in passages.get((sid, digest, row["locator"]), ())):
            raise ValueError(f"Unverified source edge quotation for {sid}: {start} / {verb} / {end}.")
    direct = {t for t in graph if str(t[1]).startswith(prefix + "relation:")}
    if direct != edges or set(graph.subjects(RDF.type, kc.LocalRelation)) != records:
        raise ValueError(f"Directed RDF edges and cited source edge records differ for {sid}.")
    return len(edges)


def alignment_inventory(bundle, graphs):
    """Match the source-to-domain decisions in the analysis to their exported RDF."""
    kc = Namespace("urn:knowledge-catalog:vocabulary:")
    evidence = graphs["evidence"]
    prefix = "urn:knowledge-catalog:" + ":".join(iri_segment(bundle[k], safe="") for k in ("domain_id", "topic_id")) + ":"

    def iri(*parts):
        return URIRef(prefix + ":".join(iri_segment(part, safe="") for part in parts))

    sources = {s["source_id"]: s for s in bundle["sources"] if s["status"] == "analyzed"}
    local = {(sid, c["id"]): c for sid, source in sources.items() for c in source["concepts"]}
    canonical = {c["id"] for c in bundle["model"]["concepts"]}
    records, decisions = set(), {}
    for row in bundle["model"]["mappings"]:
        sid, lid, cid = key = (row["source_id"], row["local_id"], row["canonical_id"])
        if key in decisions or (sid,lid) not in local or cid not in canonical:
            raise ValueError(f"Duplicate or out-of-scope alignment {key}.")
        node = iri("alignment", *key)
        native, target = iri("local",sid,lid), iri("canonical",cid)
        owner = iri("source",sid)
        if ((native, RDF.type, kc.LocalConcept) not in evidence or set(evidence.objects(native,kc.source)) != {owner}
                or set(evidence.objects(owner,kc.sha256)) != {Literal(sources[sid]["sha256"])}
                or not any((target, RDF.type, kc.CanonicalConcept) in g for g in (graphs["schema"],evidence))):
            raise ValueError(f"Alignment endpoints or source version differ for {key}.")
        concept = local[sid,lid]
        for prop, field in ((kc.quote,"quote"),(kc.locator,"locator")):
            if set(evidence.objects(native,prop)) != {Literal(concept[field])}:
                raise ValueError(f"RDF source term citation differs from its declared alignment endpoint for {key}.")
        for prop, value in ((kc.local,native),(kc.canonical,target),(kc.match,Literal(row["match"])),
                            (kc.rationale,Literal(row["rationale"]))):
            if set(evidence.objects(node,prop)) != {value}:
                raise ValueError(f"RDF alignment differs from the declared decision for {key} at {prop}.")
        if row["match"] not in {"exact","equivalent","broader","narrower","distinct","related"}:
            raise ValueError(f"Unknown alignment type for {key}.")
        records.add(node)
        decisions[key] = row["match"]
    if records != set(evidence.subjects(RDF.type,kc.Alignment)):
        raise ValueError("The set of RDF alignment records differs from the declared decisions.")
    return decisions, local, sources


def verify_observation_inventory(bundle, local_graphs, evidence_graph, passages):
    """Check the actor and qualification of every source observation in both RDF layers."""
    kc = Namespace("urn:knowledge-catalog:vocabulary:")
    prefix = "urn:knowledge-catalog:" + ":".join(iri_segment(bundle[k], safe="") for k in ("domain_id", "topic_id"))

    def iri(*parts):
        return URIRef(prefix + ":" + ":".join(iri_segment(part, safe="") for part in parts))

    subjects = {s["id"]: iri("subject", s["id"]) for s in bundle["subjects"]}
    if set(evidence_graph.subjects(RDF.type, kc.Subject)) != set(subjects.values()):
        raise ValueError("RDF specimens differ from the topic specimen inventory.")
    seen, counts = set(), {}
    fields = (kc.subject, kc.local, kc.source, kc.state, kc.qualifier, kc.locator, kc.quote)
    for source in bundle["sources"]:
        sid = source["source_id"]
        if source["status"] != "analyzed":
            if source["observations"]:
                raise ValueError(f"An unanalyzed source contains observations: {sid}.")
            continue
        graph, digest = local_graphs[sid]
        terms = {c["id"]: iri("local", sid, c["id"]) for c in source["concepts"]}
        expected, actual = Counter(), Counter()
        for obs in source["observations"]:
            if obs["subject_id"] not in subjects or obs["local_id"] not in terms:
                raise ValueError(f"An observation has a foreign specimen or source concept in {sid}.")
            if obs["state"] not in {"present", "conditional", "absent"}:
                raise ValueError(f"Expected a documented observation state in {sid}.")
            text = obs["quote"]
            if not text.strip() or not any(text in p for p in passages.get((sid, digest, obs["locator"]), ())):
                raise ValueError(f"Unverified observation quotation in {sid} at {obs['locator']}.")
            row = (subjects[obs["subject_id"]], terms[obs["local_id"]], iri("source", sid), Literal(obs["state"]),
                   Literal(obs.get("qualifier", "")), Literal(obs["locator"]), Literal(text))
            expected[row] += 1
        for node in graph.subjects(RDF.type, kc.Observation):
            if node in seen:
                raise ValueError(f"Observation record belongs to multiple source graphs: {node}.")
            seen.add(node)
            values = []
            for field in fields:
                local = set(graph.objects(node, field))
                if len(local) != 1 or local != set(evidence_graph.objects(node, field)):
                    raise ValueError(f"Ambiguous or mismatched observation field {field} in {sid}.")
                values.append(local.pop())
            if (values[0], RDF.type, kc.Subject) not in graph or (values[1], RDF.type, kc.LocalConcept) not in graph:
                raise ValueError(f"An observation participant is missing from source graph {sid}.")
            actual[tuple(values)] += 1
        if actual != expected:
            raise ValueError(f"RDF observations differ from the documented specimens, conditions or passages in {sid}.")
        counts[sid] = sum(actual.values())
    if seen != set(evidence_graph.subjects(RDF.type, kc.Observation)):
        raise ValueError("The set of RDF observation records differs across the source and evidence graphs.")
    return counts


def check_alignment_witness(probe, inventory, refs):
    """An example can disprove containment or identity; agreement by itself proves neither."""
    decisions, terms, sources = inventory
    sid, lid = probe["source_id"], probe["local_id"]
    key = (sid, lid, probe["canonical_id"])
    if not isinstance(probe["scenario"],str) or not probe["scenario"].strip():
        raise ValueError(f"Describe the documented alignment scenario for {key}.")
    for field in ("local_evidence","scenario_evidence"):
        index = probe[field]
        if type(index) is not int or not 0 <= index < len(refs):
            raise ValueError(f"{field} must index a verified case citation.")
    anchor = refs[probe["local_evidence"]]
    scenario = refs[probe["scenario_evidence"]]
    if scenario["sha256"] != sources.get(scenario["source_id"], {}).get("sha256"):
        raise ValueError(f"The scenario does not cite an analyzed source in the selected topic for {key}.")
    term = terms.get((sid,lid))
    if (term is None or anchor["source_id"] != sid or anchor["sha256"] != sources[sid]["sha256"]
            or anchor["locator"] != term["locator"] or anchor["quote"] not in term["quote"]):
        raise ValueError(f"The local alignment anchor does not cite the selected term for {key}.")
    applies = probe["local_applies"], probe["canonical_applies"]
    if any(value not in ("yes","no","unknown") for value in applies):
        raise ValueError("Use yes, no or unknown for each reviewed membership.")
    relation = decisions.get(key)
    reading = "no_counterexample"
    if relation is None:
        reading = "missing_mapping"
    elif "unknown" in applies:
        reading = "inconclusive"
    elif applies == ("yes","no") and relation in {"exact","equivalent","narrower"}:
        reading = "contradicted"
    elif applies == ("no","yes") and relation in {"exact","equivalent","broader"}:
        reading = "contradicted"
    return {**probe, "recorded_match": relation, "reading": reading}


def verify_published_schema(bundle, graphs, publication, decisions):
    """Rebuild the reviewed schema and trace its directed edges to their source mappings."""
    model = bundle["model"]
    review = model.get("schema_review")
    if review is None or publication.get("policy") != "connected-schema-v1" or publication["status"] != "passed":
        raise ValueError("Published-schema verification requires a reviewed connected-schema-v1 analysis.")
    prefix = "urn:knowledge-catalog:" + ":".join(iri_segment(bundle[k], safe="") for k in ("domain_id", "topic_id"))

    def iri(*parts):
        return URIRef(prefix + ":" + ":".join(iri_segment(p, safe="") for p in parts))

    def key(edge):
        return edge["from_id"], edge["predicate"], edge["to_id"]

    concepts = {c["id"]: c for c in model["concepts"]}
    relations = {key(e): e for e in model["relations"]}
    term_roles = {r["id"]: r["role"] for r in review["concepts"]}
    edge_roles = {key(r): r["role"] for r in review["relations"]}
    if (len(concepts) != len(model["concepts"]) or len(relations) != len(model["relations"])
            or term_roles.keys() != concepts.keys() or edge_roles.keys() != relations.keys()
            or len(review["concepts"]) != len(concepts) or len(review["relations"]) != len(relations)):
        raise ValueError("The schema review must classify every term and relation exactly once.")
    reusable = {term for term, role in term_roles.items() if role == "schema"}
    approved_edges = {edge for edge, role in edge_roles.items() if role == "schema"}
    if any(a not in reusable or b not in reusable for a, _, b in approved_edges):
        raise ValueError("A schema edge references a term classified outside the reusable schema.")
    connected = {term for a, _, b in approved_edges if a != b for term in (a, b)}
    published_edges = {e for e in approved_edges if e[0] in connected and e[2] in connected}
    withheld = {t["id"] for t in publication["withheld_concepts"]}
    if (withheld != reusable - connected or publication["invalid_relations"]
            or (len(connected), len(published_edges)) != (publication["published_concepts"], publication["published_relations"])):
        raise ValueError("Publication inventory differs from the reviewed neighbor relationships.")

    kc = Namespace("urn:knowledge-catalog:vocabulary:")
    expected = Graph()
    scheme = iri("domain-ontology")
    for prop, value in ((RDF.type, OWL.Ontology), (RDF.type, SKOS.ConceptScheme),
                        (OWL.versionInfo, Literal(bundle["analysis_revision"])), (RDFS.label, Literal(model["title"]))):
        expected.add((scheme, prop, value))
    for term in connected:
        node, definition = iri("canonical", term), concepts[term]
        for prop, value in ((RDF.type, SKOS.Concept), (RDF.type, kc.CanonicalConcept), (SKOS.inScheme, scheme),
                            (SKOS.prefLabel, Literal(definition["label"])), (SKOS.definition, Literal(definition["definition"]))):
            expected.add((node, prop, value))
    for group in model.get("report_groups", []):
        members = connected.intersection(group["concepts"])
        if members:
            collection = iri("report-group", group["id"])
            for prop, value in ((RDF.type, SKOS.Collection), (SKOS.prefLabel, Literal(group["label"])),
                                (SKOS.definition, Literal(group["definition"]))):
                expected.add((collection, prop, value))
            for term in members:
                expected.add((collection, SKOS.member, iri("canonical", term)))

    equivalent = defaultdict(set)
    for (source, local, canonical), match in decisions.items():
        if match in {"exact", "equivalent"}:
            equivalent[source, local].add(canonical)
    evidence = graphs["evidence"]
    citations = 0
    for a, verb, b in published_edges:
        edge = iri("canonical-edge", a, verb, b)
        origin, target = iri("canonical", a), iri("canonical", b)
        expected.add((origin, iri("relation", verb), target))
        for prop, value in ((RDF.type, kc.DomainRelation), (kc.origin, origin), (kc.target, target), (kc.predicate, Literal(verb))):
            expected.add((edge, prop, value))
        witnesses = set()
        for ref in relations[a, verb, b]["evidence"]:
            sid = ref["source_id"]
            start, rel, end = key(ref)
            witness = iri("edge", sid, start, rel, end)
            if (rel != verb or equivalent[sid, start] != {a} or equivalent[sid, end] != {b}
                    or (witness, RDF.type, kc.LocalRelation) not in evidence):
                raise ValueError(f"Source relation does not support the directed schema assertion {a} {verb} {b}.")
            witnesses.add(witness)
        if not witnesses or set(evidence.objects(edge, PROV.wasDerivedFrom)) != witnesses:
            raise ValueError(f"Published relation has missing or unexpected source witnesses: {a} {verb} {b}.")
        citations += len(witnesses)

    actual = set(graphs["schema"])
    missing, extra = set(expected) - actual, actual - set(expected)
    if missing or extra:
        describe = lambda triples: sorted(" ".join(t.n3() for t in row) for row in triples)[:1]
        raise ValueError(f"Published RDF differs from the reviewed schema ({len(missing)} missing, {len(extra)} extra). "
                         f"First differences: {describe(missing)} {describe(extra)}")
    return {"concepts": len(connected), "relations": len(published_edges), "source_witnesses": citations,
            "withheld_concepts": sorted(withheld)}


def verify(archive_path, suite_path, corpus_path=None, *, all_source_edges=False, all_alignments=False,
           all_source_observations=False, published_schema=False):
    suite_bytes = suite_path.read_bytes()
    suite = json.loads(suite_bytes)
    archive_bytes = archive_path.read_bytes()
    with ZipFile(io.BytesIO(archive_bytes)) as archive:
        bundle = json.loads(archive.read("analysis.json"))
        publication = None
        if published_schema:
            for member in ("analysis.json", "publication-review.json", "ontology.ttl", "data.ttl"):
                if archive.namelist().count(member) != 1:
                    raise ValueError(f"Published-schema verification needs exactly one {member}.")
            publication = json.loads(archive.read("publication-review.json"))
            all_source_edges = all_alignments = True
        for key in ("domain_id", "topic_id"):
            if suite[key] != bundle[key]:
                raise ValueError(f"{key} differs between the suite and archive.")
        graphs = {
            scope: Graph().parse(data=archive.read(file), format="turtle")
            for scope, file in (("schema", "ontology.ttl"), ("evidence", "data.ttl"))
        }
        if any(case["graph"] == "predicate_notes" for case in suite["cases"]):
            graphs["predicate_notes"] = load_predicate_notes(archive, bundle)
        local_graphs = {}
        selected = set()
        for case in suite["cases"]:
            if case["graph"] == "source":
                sid = case.get("source_id")
                if not isinstance(sid, str) or not sid:
                    raise ValueError("A source graph question needs its source_id.")
                selected.add(sid)
            elif "source_id" in case:
                raise ValueError("A case-level source_id requires graph=source.")
        if all_source_edges or all_source_observations:
            selected.update(s["source_id"] for s in bundle["sources"] if s["status"] == "analyzed")
        for sid in sorted(selected):
            local_graphs[sid] = load_source_graph(archive, bundle, graphs["evidence"], sid)
        with archive.open("evidence.csv") as raw:
            evidence = defaultdict(set)
            for row in csv.DictReader(
                io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            ):
                evidence[row["source_id"], row["sha256"], row["locator"]].add(
                    row["quote"]
                )
        corpus_count = archive.namelist().count("captured-documents.json")
        if corpus_count > 1:
            raise ValueError("The archive contains multiple captured-document inventories.")
        embedded = archive.read("captured-documents.json") if corpus_count and corpus_path is None else None
    corpus_sha = None
    citation_basis = "archived_evidence_ledger"
    if corpus_path is not None or embedded is not None:
        raw = corpus_path.read_bytes() if corpus_path is not None else embedded
        evidence = captured_passages(bundle, raw, require_complete=embedded is not None)
        corpus_sha = hashlib.sha256(raw).hexdigest()
        citation_basis = "archived_captured_documents" if embedded is not None else "captured_documents"
    edge_counts = {s["source_id"]: verify_source_edges(local_graphs[s["source_id"]][0], bundle, s, evidence)
                   for s in bundle.get("sources", []) if s["source_id"] in local_graphs}
    observations = (verify_observation_inventory(bundle, local_graphs, graphs["evidence"], evidence)
                    if all_source_observations else None)
    inventory = alignment_inventory(bundle,graphs) if all_alignments or any("alignment_witness" in c for c in suite["cases"]) else None
    schema_counts = verify_published_schema(bundle, graphs, publication, inventory[0]) if published_schema else None
    declared = bundle["model"]["questions"]
    rows, exercised, seen = [], set(), set()
    for case in suite["cases"]:
        name, question = case["id"], case["question"]
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in seen
            or question not in declared
        ):
            raise ValueError(
                f"Invalid, duplicate or unassigned competency case: {name}."
            )
        seen.add(name)
        scope = case["graph"]
        if scope == "union" and scope not in graphs:
            graphs[scope] = graphs["schema"] + graphs["evidence"]
        if scope == "source":
            sid = case["source_id"]
            target_graph, digest = local_graphs[sid]
        elif scope in graphs:
            target_graph = graphs[scope]
        else:
            raise ValueError(f"Unknown graph scope: {scope}.")
        if not case["evidence"]:
            raise ValueError(f"Case {name} needs a source-backed expectation.")
        citations = []
        for ref in case["evidence"]:
            if any(ref.get(k,bundle[k]) != bundle[k] for k in ("domain_id","topic_id")):
                raise ValueError(f"Case {name} cites evidence from another domain or topic.")
            key = ref["source_id"], ref["sha256"], ref["locator"]
            if scope == "source" and key[:2] != (sid, digest):
                raise ValueError(f"Case {name} cites evidence from outside its selected source capture.")
            quote = ref["quote"]
            if (
                not isinstance(quote, str)
                or not quote.strip()
                or not any(quote in passage for passage in evidence.get(key, ()))
            ):
                help_text = (
                    " Export the ontology with source documents or supply --corpus to check the saved paragraphs."
                    if citation_basis == "archived_evidence_ledger" else ""
                )
                raise ValueError(f"Case {name} has an unverified source reference at {key}." + help_text)
            citations.append(dict(ref))
        full_query = suite.get("prefixes", "") + "\n" + case["query"]
        ok, observed = check_query(target_graph, full_query, case["expected"])
        alignment = None
        if "alignment_witness" in case:
            if scope not in {"evidence","union"}:
                raise ValueError("An alignment witness belongs to the evidence or union graph.")
            alignment = check_alignment_witness(case["alignment_witness"],inventory,citations)
            if alignment["reading"] in {"contradicted", "missing_mapping"}:
                ok = False
            elif ok and alignment["reading"] == "inconclusive":
                ok = None
        rows.append(
            {
                "id": name,
                "question": question,
                "graph": scope,
                **({"source_id": sid, "sha256": digest} if scope == "source" else {}),
                "expected": case["expected"],
                "observed": observed,
                "matches": ok,
                **({"alignment_witness":alignment} if alignment is not None else {}),
                "evidence": citations,
            }
        )
        exercised.add(question)
    missing = [q for q in declared if q not in exercised]
    return {
        "domain_id": bundle["domain_id"],
        "topic_id": bundle["topic_id"],
        "analysis_revision": bundle["analysis_revision"],
        "archive_sha256": hashlib.sha256(archive_bytes).hexdigest(),
        "suite_sha256": hashlib.sha256(suite_bytes).hexdigest(),
        "citation_basis": citation_basis,
        "verified_source_edges": edge_counts,
        "verified_source_observations": observations,
        "verified_alignments": len(inventory[0]) if inventory is not None else None,
        "verified_published_schema": schema_counts,
        "corpus_sha256": corpus_sha,
        "status": "failed"
        if any(r["matches"] is False for r in rows)
        else "incomplete"
        if missing or not rows or any(r["matches"] is None for r in rows)
        else "passed",
        "questions_total": len(declared),
        "questions_exercised": len(exercised),
        "untested_questions": missing,
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("suite", type=Path)
    parser.add_argument("--all-source-edges", action="store_true",
                        help="Verify every analyzed source's directed triples, individual witnesses and pinned quotes.")
    parser.add_argument("--all-alignments", action="store_true",
                        help="Compare the complete source-to-domain mapping inventory and its RDF decisions.")
    parser.add_argument("--all-source-observations", action="store_true",
                        help="Verify specimen, term, state, qualifier and cited passage in every source observation.")
    parser.add_argument("--published-schema", action="store_true",
                        help="Verify the entire reviewed RDF schema, neighboring terms and source witnesses, including all source edges and alignments.")
    parser.add_argument(
        "--corpus",
        type=Path,
        help="Check quotes against independent pinned passage text.",
    )
    args = parser.parse_args()
    try:
        result = verify(args.archive, args.suite, args.corpus, all_source_edges=args.all_source_edges,
                        all_alignments=args.all_alignments, all_source_observations=args.all_source_observations,
                        published_schema=args.published_schema)
    except Exception as error:  # noqa: BLE001 -- third-party query processor failures use exit code 2
        parser.exit(2, f"Competency suite could not run: {error}\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return {"passed": 0, "failed": 1, "incomplete": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
