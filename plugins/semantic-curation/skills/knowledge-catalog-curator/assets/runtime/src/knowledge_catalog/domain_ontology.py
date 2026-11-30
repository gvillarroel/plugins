"""Source-local ontologies and explicit, evidence-preserving alignment within one topic."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import domains
from .domain_predicate_notes import validate_registry
from .domain_schema_review import SchemaReview, publication_summary, schema_audit, schema_summary
from .domain_semantics import _advance
from .domain_specimens import SpecimenCase, validate_specimens

SCHEMA = """
CREATE TABLE IF NOT EXISTS ontology_stages (
 domain_id TEXT NOT NULL REFERENCES domains(id), topic_id TEXT NOT NULL, source_id TEXT NOT NULL,
 digest TEXT NOT NULL, graph TEXT NOT NULL, PRIMARY KEY(domain_id,topic_id,source_id)
);
CREATE TABLE IF NOT EXISTS ontology_proposals (
 domain_id TEXT NOT NULL REFERENCES domains(id), topic_id TEXT NOT NULL, id TEXT NOT NULL,
 base_revision INTEGER NOT NULL, draft_digest TEXT NOT NULL, bundle TEXT NOT NULL,
 applied_revision INTEGER, PRIMARY KEY(domain_id,topic_id,id)
);
CREATE TABLE IF NOT EXISTS ontology_analyses (
 domain_id TEXT NOT NULL REFERENCES domains(id), topic_id TEXT NOT NULL, revision INTEGER NOT NULL,
 title TEXT NOT NULL, bundle TEXT NOT NULL, PRIMARY KEY(domain_id,topic_id,revision)
);
CREATE TABLE IF NOT EXISTS ontology_alignment_parts (
 domain_id TEXT NOT NULL REFERENCES domains(id), topic_id TEXT NOT NULL, part_id TEXT NOT NULL,
 digest TEXT NOT NULL, part TEXT NOT NULL, pins TEXT NOT NULL, PRIMARY KEY(domain_id,topic_id,part_id)
);
"""

Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Label = Annotated[str, Field(min_length=1, max_length=512)]
Text = Annotated[str, Field(min_length=1, max_length=4096)]
IDENTITY = {"exact", "equivalent"}


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Citation(_Input):
    locator: Label
    quote: Annotated[str, Field(min_length=1, max_length=800)]


class Concept(_Input):
    id: Id
    label: Label
    definition: Text


class LocalConcept(Concept, Citation):
    pass


class Edge(_Input):
    from_id: Id
    predicate: Id
    to_id: Id


class LocalRelation(Edge, Citation):
    pass


class Observation(Citation):
    subject_id: Id
    local_id: Id
    state: Literal["present", "conditional", "absent"]
    qualifier: Annotated[str, Field(max_length=4096)] = ""


class SourceGraph(_Input):
    """A disposition and source vocabulary authored by reading one pinned document."""

    source_id: Id
    sha256: Digest | None
    status: Literal["analyzed", "out_of_scope", "no_evidence", "unavailable"]
    note: Text
    concepts: list[LocalConcept] = Field(default_factory=list)
    relations: list[LocalRelation] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)

    @model_validator(mode="after")
    def graph_integrity(self):
        if self.status == "analyzed" and (not self.concepts or not self.sha256):
            raise ValueError("An analyzed source needs a captured document and at least one cited concept.")
        if self.status != "analyzed" and (self.concepts or self.observations or self.relations):
            raise ValueError("Only an analyzed source can contain concepts, relations or observations.")
        if self.status == "no_evidence" and not self.sha256:
            raise ValueError("Read a captured source before recording a no-evidence disposition.")
        ids = _unique([item.id for item in self.concepts], "source-local concept ID")
        _unique([_edge_key(e) for e in self.relations], "source-local relation")
        _unique(
            [(o.subject_id, o.local_id, o.state, o.qualifier, o.locator, o.quote) for o in self.observations],
            "observation",
        )
        for rel in self.relations:
            if rel.from_id not in ids or rel.to_id not in ids:
                raise ValueError("A source-local relation must connect concepts inside its own source.")
        for obs in self.observations:
            if obs.local_id not in ids:
                raise ValueError("An observation must reference a concept inside its own source.")
            if obs.state in {"conditional", "absent"} and not obs.qualifier:
                raise ValueError("Specify the scope of a conditional or explicitly absent observation.")
        return self


class Mapping(_Input):
    source_id: Id
    local_id: Id
    canonical_id: Id
    match: Literal["exact", "equivalent", "broader", "narrower", "related", "distinct"]
    rationale: Text


class EdgeEvidence(Edge):
    source_id: Id


class CanonicalRelation(Edge):
    evidence: list[EdgeEvidence] = Field(min_length=1)


class PredicateWitness(EdgeEvidence, Citation):
    sha256: Digest


class PredicateExample(Edge):
    witness: PredicateWitness
    interpretation: Text


class PredicateDefinition(_Input):
    predicate: Id
    label: Label
    definition: Text
    forward_reading: Label
    reverse_reading: Label
    subject_role: Label
    object_role: Label
    modality: Label
    scope: Text
    examples: list[PredicateExample] = Field(min_length=1)
    counterexamples: list[PredicateExample] = Field(default_factory=list)


class PredicateRegistry(_Input):
    domain_id: Id
    topic_id: Id
    reviewed_at_revision: int = Field(ge=1)
    definitions: list[PredicateDefinition] = Field(min_length=1)


class ReportGroup(_Input):
    """A reviewed branch of the editorial breakdown. Membership is for navigation."""

    id: Id
    label: Label
    definition: Text
    concepts: list[Id] = Field(min_length=1)


class AlignmentHeader(_Input):
    title: Label
    scope: Text
    questions: list[Label] = Field(min_length=1)
    subjects: list[Id] = Field(default_factory=list)
    predicate_registry: PredicateRegistry | None = Field(
        default=None, description="Editorial meanings with cited examples and counterexamples for this topic. "
        "Omit to retain prior meanings; use null to clear the registry.",
    )
    schema_review: SchemaReview | None = Field(
        default=None,
        description="Classify each concept and directed assertion before applying a domain schema.",
    )
    map_focus: list[Id] = Field(default_factory=list)
    report_groups: list[ReportGroup] = Field(default_factory=list)
    specimen_cases: list[SpecimenCase] | None = Field(
        default=None,
        description="Independent expected results for named specimens. Omit to keep the applied suite; [] clears it.",
    )


class AlignmentPart(_Input):
    header: AlignmentHeader | None = None
    concepts: list[Concept] = Field(default_factory=list)
    mappings: list[Mapping] = Field(default_factory=list)
    relations: list[CanonicalRelation] = Field(default_factory=list)


class DomainModel(AlignmentHeader):
    concepts: list[Concept] = Field(min_length=1)
    mappings: list[Mapping] = Field(min_length=1)
    relations: list[CanonicalRelation] = Field(default_factory=list)


def _unique(values, field):
    unique = set(values)
    if len(unique) != len(values):
        raise ValueError(f"Duplicate {field}.")
    return unique


def _edge_key(edge):
    return edge.from_id, edge.predicate, edge.to_id


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _inventory(conn, domain_id):
    rows = conn.execute(
        """SELECT i.id source_id, i.title, COALESCE(d.url,i.reference) url, d.sha256,
                  i.description, i.subtype,
                  COALESCE(d.passage_count,0) passage_count
             FROM items i LEFT JOIN domain_documents d
               ON d.domain_id=i.domain_id AND d.source_id=i.id AND d.current=1
            WHERE i.domain_id=? AND i.kind='source' ORDER BY i.id""",
        (domain_id,),
    )
    inventory = {}
    for row in rows:
        header = dict(row)
        description, subtype = header.pop("description"), header.pop("subtype")
        if not header["sha256"]:
            header["metadata_sha256"] = _digest([header["title"], header["url"], description, subtype])
        inventory[header["source_id"]] = header
    return inventory


def _stage_value(graph, header):
    raw = graph.model_dump()
    if "metadata_sha256" in header:
        raw["metadata_sha256"] = header["metadata_sha256"]
    return raw


def _staged(conn, domain_id, topic_id, inventory):
    rows = conn.execute(
        "SELECT source_id,digest,graph FROM ontology_stages WHERE domain_id=? AND topic_id=?",
        (domain_id, topic_id),
    )
    stages = {}
    for row in rows:
        source = inventory.get(row["source_id"])
        graph = json.loads(row["graph"])
        metadata_digest = graph.pop("metadata_sha256", None)
        if (
            source
            and source["sha256"] == graph["sha256"]
            and source.get("metadata_sha256") == metadata_digest
        ):
            stages[row["source_id"]] = (row["digest"], graph)
    return stages


def _coverage(sources):
    statuses = Counter(s["status"] for s in sources)
    counts = {k: statuses[k] for k in ("analyzed", "out_of_scope", "no_evidence", "unavailable", "pending")}
    complete = bool(sources) and not counts["unavailable"] and not counts["pending"]
    return {"total": len(sources), **counts, "complete": complete}


def _manifest_rows(inventory, stages):
    result = []
    for key, header in inventory.items():
        stage_id, graph = stages.get(key, (None, {}))
        result.append(
            {
                **header,
                "stage_id": stage_id,
                "status": graph.get("status", "pending"),
                "note": graph.get("note", ""),
            }
        )
    return result


def _latest_revision(conn, domain_id, topic_id):
    return conn.execute(
        "SELECT MAX(revision) FROM ontology_analyses WHERE domain_id=? AND topic_id=?", (domain_id, topic_id)
    ).fetchone()[0]


def ontology_manifest(store, domain_id, topic_id):
    domains._id(topic_id)
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        inventory = _inventory(conn, domain_id)
        stages = _staged(conn, domain_id, topic_id, inventory)
        rows = _manifest_rows(inventory, stages)
        return {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "domain_revision": domain["revision"],
            "analysis_revision": _latest_revision(conn, domain_id, topic_id),
            "coverage": _coverage(rows),
            "sources": rows,
            "alignment_parts": _part_headers(conn, domain_id, topic_id),
        }


def _check_quotes(conn, domain_id, graph):
    if not graph.sha256:
        return
    doc = conn.execute(
        "SELECT url,passage_count,passages FROM domain_documents WHERE domain_id=? AND source_id=? AND sha256=?",
        (domain_id, graph.source_id, graph.sha256),
    ).fetchone()
    if not doc:
        raise ValueError(f"This domain does not contain the pinned source document for {domain_id}/{graph.source_id}.")
    try:
        captured = [{"locator": p["locator"], "text": p["text"]} for p in json.loads(doc["passages"])]
        passages = {p["locator"]: p["text"] for p in captured if isinstance(p["locator"], str) and p["locator"]}
        digest = hashlib.sha256("\n\n".join(p["text"] for p in captured).encode()).hexdigest()
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError(f"Invalid captured passages for {domain_id}/{graph.source_id}.") from exc
    if len(passages) != len(captured) or doc["passage_count"] != len(captured) or digest != graph.sha256:
        raise ValueError(f"Passages, locators or SHA-256 differ from the pinned document for {domain_id}/{graph.source_id}.")
    for item in [*graph.concepts, *graph.relations, *graph.observations]:
        if item.quote not in passages.get(item.locator, ""):
            raise ValueError(
                f"Evidence for {graph.source_id} must occur verbatim at {item.locator} in the pinned version."
            )
    return doc, captured


def stage_source_ontology(store, domain_id, topic_id, expected_revision, source, expected_stage_id=None):
    domains._id(topic_id)
    graph = SourceGraph.model_validate(source)
    with store._transaction(write=True) as conn:
        domains._revision(store._summary(conn, domain_id), expected_revision)
        header = _inventory(conn, domain_id).get(graph.source_id)
        if not header or graph.sha256 != header["sha256"]:
            raise ValueError("Source not in this domain or its document changed. Read the current manifest.")
        raw = _stage_value(graph, header)
        digest = _digest(raw)
        _check_quotes(conn, domain_id, graph)
        known = {
            r[0]
            for r in conn.execute("SELECT id FROM items WHERE domain_id=? AND kind='taxonomy'", (domain_id,))
        }
        if any(obs.subject_id not in known for obs in graph.observations):
            raise ValueError("Every observed subject must belong to this domain's taxonomy.")
        key = (domain_id, topic_id, graph.source_id)
        before = conn.execute(
            "SELECT digest,graph FROM ontology_stages WHERE domain_id=? AND topic_id=? AND source_id=?", key
        ).fetchone()
        unchanged = bool(before and before["digest"] == digest)
        if not unchanged:
            old_digest = before["digest"] if before else None
            previous = json.loads(before["graph"]) if before else {}
            same_version = (
                before
                and previous["sha256"] == graph.sha256
                and previous.get("metadata_sha256") == header.get("metadata_sha256")
            )
            if (expected_stage_id is not None or same_version) and expected_stage_id != old_digest:
                raise ValueError("The source draft changed. Read its stage_id and submit expected_stage_id.")
            conn.execute(
                """INSERT INTO ontology_stages VALUES (?,?,?,?,?)
                            ON CONFLICT(domain_id,topic_id,source_id) DO UPDATE SET
                            digest=excluded.digest,graph=excluded.graph""",
                (*key, digest, _json(raw)),
            )
        return {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "domain_revision": expected_revision,
            "source_id": graph.source_id,
            "stage_id": digest,
            "unchanged": unchanged,
            "status": graph.status,
        }


def _validate_alignment(model, sources, subject_labels):
    subjects = _unique(model.subjects, "subject")
    if subjects - subject_labels.keys():
        raise ValueError("Every comparison subject must be a taxonomy item in this domain.")
    canonical = _unique([c.id for c in model.concepts], "canonical concept ID")
    if _unique(model.map_focus, "map focus concept") - canonical:
        raise ValueError("Each map focus must identify a canonical concept in this topic.")
    _unique([group.id for group in model.report_groups], "report group ID")
    grouped = _unique([key for group in model.report_groups for key in group.concepts], "grouped concept")
    if grouped - canonical:
        raise ValueError("Report groups must reference canonical concepts in the selected topic.")
    local = {(s.source_id, c.id) for s in sources for c in s.concepts}
    edges = {(s.source_id, *_edge_key(e)) for s in sources for e in s.relations}
    if any(obs.subject_id not in subjects for s in sources for obs in s.observations):
        raise ValueError("The model must include every observed comparison subject.")
    mappings = set()
    identity = {}
    for m in model.mappings:
        key = (m.source_id, m.local_id)
        if key not in local or m.canonical_id not in canonical:
            raise ValueError("A mapping references an unknown source-local or canonical concept.")
        pair = (*key, m.canonical_id)
        if pair in mappings:
            raise ValueError("Duplicate or contradictory alignment for a local/canonical pair.")
        mappings.add(pair)
        if m.match in IDENTITY:
            if key in identity:
                raise ValueError("A local concept cannot have two equivalent canonical identities.")
            identity[key] = m.canonical_id
    if {(source_id, local_id) for source_id, local_id, _ in mappings} != local:
        raise ValueError("Every extracted source-local concept needs an explicit alignment decision.")
    if {c for _, _, c in mappings} != canonical:
        raise ValueError("Every canonical concept needs at least one source alignment.")
    _unique([_edge_key(e) for e in model.relations], "canonical relation")
    for rel in model.relations:
        _unique([(e.source_id, *_edge_key(e)) for e in rel.evidence], "canonical relation evidence")
        for e in rel.evidence:
            if (
                (e.source_id, *_edge_key(e)) not in edges
                or rel.predicate != e.predicate
                or identity.get((e.source_id, e.from_id)) != rel.from_id
                or identity.get((e.source_id, e.to_id)) != rel.to_id
            ):
                raise ValueError(
                    "A canonical edge must match a cited directed source relation and equivalent endpoints."
                )


def _summarize(model, sources):
    source_sets = defaultdict(set)
    hashes = {s.source_id: s.sha256 for s in sources}
    all_sources = defaultdict(set)
    subject_sets = defaultdict(set)
    counts = Counter()
    identity = {}
    for m in model.mappings:
        counts[m.canonical_id] += 1
        all_sources[m.canonical_id].add(m.source_id)
        if m.match in IDENTITY:
            source_sets[m.canonical_id].add(m.source_id)
            identity[m.source_id, m.local_id] = m.canonical_id
    for s in sources:
        for o in s.observations:
            concept = identity.get((s.source_id, o.local_id))
            if concept and o.state != "absent":
                subject_sets[concept].add(o.subject_id)
    patterns = []
    for concept in model.concepts:
        count = len({hashes[source_id] for source_id in source_sets[concept.id]})
        category = "shared" if count > 1 else "single-source" if count else "unresolved"
        patterns.append(
            {
                **concept.model_dump(),
                "category": category,
                "source_count": count,
                "source_assignment_count": len(source_sets[concept.id]),
                "aligned_source_count": len(all_sources[concept.id]),
                "subject_count": len(subject_sets[concept.id]),
                "mapping_count": counts[concept.id],
            }
        )
    categories = Counter(p["category"] for p in patterns)
    stats = {
        "local_concepts": sum(len(s.concepts) for s in sources),
        "local_relations": sum(len(s.relations) for s in sources),
        "observations": sum(len(s.observations) for s in sources),
        "canonical_concepts": len(model.concepts),
        "canonical_relations": len(model.relations),
        "mappings": len(model.mappings),
        "shared_patterns": categories["shared"],
        "single_source_patterns": categories["single-source"],
        "unresolved_patterns": categories["unresolved"],
    }
    return patterns, stats


def _bundle(domain_id, topic_id, revision, model, graphs, inventory, labels):
    _validate_alignment(model, graphs, labels)
    patterns, stats = _summarize(model, graphs)
    sources = [{**inventory[s.source_id], **s.model_dump()} for s in graphs]
    bundle = {
        "schema_version": 1,
        "review_state": "applied",
        "domain_id": domain_id,
        "topic_id": topic_id,
        "base_revision": revision,
        "analysis_revision": revision + 1,
        "model": model.model_dump(
            exclude={name for name in ("report_groups", "specimen_cases") if not getattr(model, name)},
            exclude_none=True,
        ),
        "sources": sources,
        "subjects": [{"id": i, "label": labels[i]} for i in model.subjects],
        "coverage": _coverage(sources),
        "stats": stats,
        "patterns": patterns,
    }
    if model.predicate_registry:
        validate_registry(bundle)
    if model.specimen_cases:
        bundle["specimen_validation"] = _specimen_summary(bundle)
    if model.schema_review is not None:
        audit = schema_summary(bundle)
        bundle["schema_validation"] = audit
        bundle["schema_publication"] = publication_summary(bundle)
        stats.update(schema_concepts=audit["schema_concepts"], schema_relations=audit["schema_relations"])
    return bundle


def _specimen_summary(bundle):
    result = validate_specimens(bundle, bundle["model"].get("specimen_cases", []))
    return {k: v for k, v in result.items() if k != "rows"}


def _check_specimens_on_commit(bundle):
    checked = _specimen_summary(bundle)
    if checked["status"] == "failed":
        raise ValueError(
            "Specimen validation failed. Inspect the specimen_validation view and revise the proposal."
        )
    return checked


def _check_schema_on_commit(bundle):
    audit = schema_audit(bundle)
    if audit["status"] != "passed":
        first = audit["rows"][0]
        raise ValueError(
            f"Schema validation {audit['status']}: {first['id']} — {first['message']} "
            "Read schema_validation on the preview and classify the domain vocabulary."
        )
    current = publication_summary(bundle)
    if current["status"] != "passed" or current != bundle.get("schema_publication"):
        raise ValueError(
            "The publication review changed or a relation lacks a verifiable source witness. "
            "Preview the ontology again before applying it."
        )


def _subject_labels(conn, domain_id):
    return dict(
        conn.execute("SELECT id,title FROM items WHERE domain_id=? AND kind='taxonomy'", (domain_id,))
    )


def _part_headers(conn, domain_id, topic_id):
    rows = conn.execute(
        """SELECT part_id,digest FROM ontology_alignment_parts
                         WHERE domain_id=? AND topic_id=? ORDER BY part_id""",
        (domain_id, topic_id),
    )
    return [dict(row) for row in rows]


def stage_ontology_alignment(
    store, domain_id, topic_id, expected_revision, part_id, part, expected_part_digest=None
):
    """Stage a replaceable alignment batch, pinning every local graph referenced by the batch."""
    domains._id(topic_id)
    domains._id(part_id)
    part = AlignmentPart.model_validate(part) if part is not None else None
    key = (domain_id, topic_id, part_id)
    with store._transaction(write=True) as conn:
        domains._revision(store._summary(conn, domain_id), expected_revision)
        old = conn.execute(
            "SELECT digest FROM ontology_alignment_parts WHERE domain_id=? AND topic_id=? AND part_id=?", key
        ).fetchone()
        before = old[0] if old else None
        if part is None:
            if before and expected_part_digest != before:
                raise ValueError("Use the current expected_part_digest to remove an alignment batch.")
            conn.execute(
                "DELETE FROM ontology_alignment_parts WHERE domain_id=? AND topic_id=? AND part_id=?", key
            )
            return {
                "domain_id": domain_id,
                "topic_id": topic_id,
                "part_id": part_id,
                "removed": bool(before),
                "digest": None,
            }
        sources = {m.source_id for m in part.mappings} | {
            e.source_id for r in part.relations for e in r.evidence
        }
        if part.header and part.header.predicate_registry:
            for definition in part.header.predicate_registry.definitions:
                sources.update(case.witness.source_id for case in (*definition.examples, *definition.counterexamples))
        stages = _staged(conn, domain_id, topic_id, _inventory(conn, domain_id))
        if sources - stages.keys():
            raise ValueError("Stage the referenced source graphs before mapping them in a batch.")
        pins = {s: stages[s][0] for s in sources}
        raw = part.model_dump()
        if part.header is not None and "predicate_registry" not in part.header.model_fields_set:
            del raw["header"]["predicate_registry"]
        # Keep an unchanged pre-specimen header's digest stable when a client retries a stage.
        if part.header is not None and part.header.specimen_cases is None:
            del raw["header"]["specimen_cases"]
        if part.header is not None and part.header.schema_review is None:
            del raw["header"]["schema_review"]
        elif part.header is not None and "aliases" not in part.header.schema_review.model_fields_set:
            del raw["header"]["schema_review"]["aliases"]
        digest = _digest([raw, pins])
        if digest != before:
            if expected_part_digest != before:
                raise ValueError("The alignment batch changed. Read its current expected_part_digest.")
            conn.execute(
                """INSERT INTO ontology_alignment_parts VALUES (?,?,?,?,?,?)
                            ON CONFLICT(domain_id,topic_id,part_id) DO UPDATE SET
                            digest=excluded.digest,part=excluded.part,pins=excluded.pins""",
                (*key, digest, _json(raw), _json(pins)),
            )
        return {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "part_id": part_id,
            "digest": digest,
            "unchanged": digest == before,
        }


def _assemble_parts(conn, domain_id, topic_id, stages):
    combined = {"concepts": [], "mappings": [], "relations": []}
    rows = conn.execute(
        """SELECT part_id,part,pins FROM ontology_alignment_parts
                         WHERE domain_id=? AND topic_id=? ORDER BY part_id""",
        (domain_id, topic_id),
    )
    for row in rows:
        pins = json.loads(row["pins"])
        if any(k not in stages or stages[k][0] != v for k, v in pins.items()):
            raise ValueError(f"Source evidence changed. Review and restage alignment batch {row['part_id']}.")
        part = json.loads(row["part"])
        if part["header"]:
            if "title" in combined:
                raise ValueError("Provide the topic header in exactly one alignment batch.")
            combined.update(part["header"])
        for k in ("concepts", "mappings", "relations"):
            combined[k].extend(part[k])
    if "title" not in combined:
        raise ValueError("Stage one alignment batch with a topic header before preparing the model.")
    return DomainModel.model_validate(combined)


def _draft_digest(conn, domain_id, topic_id, stages, use_parts):
    state = {k: v[0] for k, v in stages.items()}
    if use_parts:
        return "parts:" + _digest([state, _part_headers(conn, domain_id, topic_id)])
    return _digest(state)


def preview_domain_ontology(store, domain_id, topic_id, expected_revision, model=None):
    domains._id(topic_id)
    with store._transaction(write=True) as conn:
        domains._revision(store._summary(conn, domain_id), expected_revision)
        inventory = _inventory(conn, domain_id)
        stages = _staged(conn, domain_id, topic_id, inventory)
        missing = sorted(inventory.keys() - stages.keys())
        if missing:
            raise ValueError(
                "Review every registered source, including exclusions and unreadable sources. Pending: "
                + ", ".join(missing[:10])
            )
        graphs = [SourceGraph.model_validate(stages[k][1]) for k in inventory]
        parsed = (
            _assemble_parts(conn, domain_id, topic_id, stages)
            if model is None
            else DomainModel.model_validate(model)
        )
        if (
            "predicate_registry" not in parsed.model_fields_set
            or parsed.predicate_registry is not None
            or parsed.specimen_cases is None
            or parsed.schema_review is None
            or "aliases" not in parsed.schema_review.model_fields_set
        ):
            row = conn.execute(
                """SELECT bundle FROM ontology_analyses WHERE domain_id=? AND topic_id=?
                   ORDER BY revision DESC LIMIT 1""",
                (domain_id, topic_id),
            ).fetchone()
            previous = json.loads(row["bundle"]) if row else {}
            previous_model = previous.get("model", {})
            previous_notes = previous_model.get("predicate_registry")
            if "predicate_registry" not in parsed.model_fields_set and previous_notes:
                parsed.predicate_registry = PredicateRegistry.model_validate(previous_notes)
            elif parsed.predicate_registry is not None and parsed.predicate_registry.model_dump() != previous_notes:
                if parsed.predicate_registry.reviewed_at_revision != expected_revision + 1:
                    raise ValueError("New or edited predicate definitions must identify the proposed analysis revision.")
            if parsed.specimen_cases is None and previous_model.get("specimen_cases"):
                parsed.specimen_cases = [
                    SpecimenCase.model_validate(case) for case in previous_model["specimen_cases"]
                ]
            previous_review = previous_model.get("schema_review")
            if parsed.schema_review is None and previous_review:
                # A review applies to meanings, alignments, assertions and their pinned evidence.
                # A case-only or navigation edit can reuse it. Semantic edits require a new review.
                current_model = parsed.model_dump()
                same_items = all(
                    current_model[k] == previous_model[k]
                    for k in ("scope", "concepts", "mappings", "relations", "subjects")
                )
                same_sources = previous["sources"] == [
                    {**inventory[g.source_id], **g.model_dump()} for g in graphs
                ]
                if same_items and same_sources:
                    parsed.schema_review = SchemaReview.model_validate(previous_review)
            elif previous_review and "aliases" not in parsed.schema_review.model_fields_set:
                parsed.schema_review.aliases = previous_review.get("aliases", [])
        bundle = _bundle(
            domain_id,
            topic_id,
            expected_revision,
            parsed,
            graphs,
            inventory,
            _subject_labels(conn, domain_id),
        )
        draft_digest = _draft_digest(conn, domain_id, topic_id, stages, model is None)
        proposal = _digest([bundle, draft_digest])
        conn.execute(
            "INSERT OR IGNORE INTO ontology_proposals VALUES (?,?,?,?,?,?,NULL)",
            (domain_id, topic_id, proposal, expected_revision, draft_digest, _json(bundle)),
        )
        return {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "domain_revision": expected_revision,
            "review_state": "proposed",
            "proposal_id": proposal,
            "coverage": bundle["coverage"],
            "stats": bundle["stats"],
            "schema_validation": bundle.get("schema_validation") or schema_summary(bundle),
            "schema_publication": bundle.get("schema_publication") or publication_summary(bundle),
            "specimen_validation": {
                **(bundle.get("specimen_validation") or _specimen_summary(bundle)),
                "analysis_revision": None,
            },
        }


def apply_domain_ontology(store, domain_id, topic_id, expected_revision, proposal_id, semantic_proposal_id=None):
    domains._id(topic_id)
    with store._transaction(write=True) as conn:
        domain = store._summary(conn, domain_id)
        row = conn.execute(
            "SELECT * FROM ontology_proposals WHERE domain_id=? AND topic_id=? AND id=?",
            (domain_id, topic_id, proposal_id),
        ).fetchone()
        if not row or type(expected_revision) is not int or row["base_revision"] != expected_revision:
            raise ValueError("Prepare a proposal for this domain, topic and revision.")
        note = f"{topic_id} · {proposal_id[:12]}"
        editorial = None
        if semantic_proposal_id is not None:
            editorial = store.semantic.reviewed_proposal(conn, domain_id, expected_revision, semantic_proposal_id)
            note += f" · semantic {semantic_proposal_id}"
        if row["applied_revision"] is not None:
            bundle = json.loads(row["bundle"])
            paired = {}
            if editorial is not None:
                history = conn.execute(
                    "SELECT action,note FROM history WHERE domain_id=? AND revision=?",
                    (domain_id, row["applied_revision"]),
                ).fetchone()
                if (editorial["applied_revision"] is None or not history
                        or (history["action"], history["note"]) != ("ontology", note)):
                    raise ValueError("These proposals were not applied together. Reopen the domain and review again.")
                paired = {"semantic_proposal_id": semantic_proposal_id, "domain_revision": editorial["applied_revision"]}
            return {
                **paired,
                "domain_id": domain_id,
                "topic_id": topic_id,
                "analysis_revision": row["applied_revision"],
                "already_applied": True,
                "schema_validation": bundle.get("schema_validation") or schema_summary(bundle),
                "schema_publication": bundle.get("schema_publication") or publication_summary(bundle),
                "specimen_validation": bundle.get("specimen_validation") or _specimen_summary(bundle),
            }
        domains._revision(domain, expected_revision)
        if editorial is not None and editorial["applied_revision"] is not None:
            raise ValueError("The semantic proposal was already applied separately. Review both proposals again.")
        inventory = _inventory(conn, domain_id)
        stages = _staged(conn, domain_id, topic_id, inventory)
        if (
            _draft_digest(conn, domain_id, topic_id, stages, row["draft_digest"].startswith("parts:"))
            != row["draft_digest"]
        ):
            raise ValueError(
                "Evidence or an alignment batch changed after preview. Review and preview the model again."
            )
        bundle = json.loads(row["bundle"])
        _check_schema_on_commit(bundle)
        specimen_validation = _check_specimens_on_commit(bundle)
        rev = _advance(conn, domain_id, expected_revision, "ontology", note)
        conn.execute(
            "INSERT INTO ontology_analyses VALUES (?,?,?,?,?)",
            (domain_id, topic_id, rev, bundle["model"]["title"], row["bundle"]),
        )
        conn.execute(
            "UPDATE ontology_proposals SET applied_revision=? WHERE domain_id=? AND topic_id=? AND id=?",
            (rev, domain_id, topic_id, proposal_id),
        )
        committed_revision = rev
        if editorial is not None:
            # The ontology write advances the revision, but leaves the reviewed catalog rows and documents intact.
            result = store.semantic._write_reviewed_changes(conn, domain_id, rev, editorial)
            committed_revision = result["applied_revision"]
            labels = _subject_labels(conn, domain_id)
            if any(labels.get(subject["id"]) != subject["label"] for subject in bundle["subjects"]):
                raise ValueError("The semantic proposal changes a specimen identity used by the reviewed ontology.")
        return {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "domain_revision": committed_revision,
            **({"semantic_proposal_id": semantic_proposal_id} if editorial is not None else {}),
            "analysis_revision": rev,
            "already_applied": False,
            "schema_validation": bundle["schema_validation"],
            "schema_publication": bundle["schema_publication"],
            "specimen_validation": specimen_validation,
            "coverage": bundle["coverage"],
            "stats": bundle["stats"],
        }


def topic_headers(conn, domain_id):
    rows = conn.execute(
        """WITH latest AS (SELECT topic_id, MAX(revision) revision FROM ontology_analyses
                            WHERE domain_id=:domain GROUP BY topic_id),
                staged AS (SELECT topic_id,count(*) staged_sources FROM ontology_stages
                            WHERE domain_id=:domain GROUP BY topic_id),
                topics AS (SELECT topic_id FROM latest UNION SELECT topic_id FROM staged
                           UNION SELECT topic_id FROM ontology_alignment_parts WHERE domain_id=:domain)
           SELECT t.topic_id,coalesce(a.title,t.topic_id) title,a.revision analysis_revision,
                  json_extract(a.bundle, '$.schema_validation.status') schema_status,
                  coalesce(s.staged_sources,0) staged_sources
             FROM topics t LEFT JOIN latest l ON l.topic_id=t.topic_id
             LEFT JOIN ontology_analyses a ON a.domain_id=:domain AND a.topic_id=t.topic_id AND a.revision=l.revision
             LEFT JOIN staged s ON s.topic_id=t.topic_id ORDER BY title,t.topic_id""",
        {"domain": domain_id},
    )
    headers = []
    for row in rows:
        header = dict(row)
        if header.pop("schema_status") == "passed":
            header["schema_reviewed"] = True
        headers.append(header)
    return headers


def list_ontology_topics(store, domain_id):
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        return {
            "domain_id": domain_id,
            "domain_revision": domain["revision"],
            "topics": topic_headers(conn, domain_id),
        }


def current_ontology_models(conn, domain_id):
    rows = conn.execute(
        """SELECT a.topic_id,a.bundle FROM ontology_analyses a JOIN (
              SELECT topic_id,MAX(revision) latest FROM ontology_analyses WHERE domain_id=? GROUP BY topic_id
           ) t ON t.topic_id=a.topic_id AND t.latest=a.revision WHERE a.domain_id=? ORDER BY a.topic_id""",
        (domain_id, domain_id),
    )
    return {r["topic_id"]: json.loads(r["bundle"]) for r in rows}


def ontology_document_versions(conn, domain_id):
    return {
        (s["source_id"], s["sha256"])
        for model in current_ontology_models(conn, domain_id).values()
        for s in model["sources"]
        if s["sha256"]
    }


def restore_ontology_models(conn, domain_id, bundles):
    """Restore reviewed models with their original source pins in the caller's atomic restore."""
    if not isinstance(bundles, dict):
        raise ValueError("Expected a topic-keyed ontology model collection.")
    domain = conn.execute("SELECT revision FROM domains WHERE id=?", (domain_id,)).fetchone()
    if domain is None:
        raise ValueError("The target domain does not exist.")
    assigned_sources = _inventory(conn, domain_id)
    assigned_subjects = _subject_labels(conn, domain_id)
    for topic_id, bundle in bundles.items():
        domains._id(topic_id)
        if (
            not isinstance(bundle, dict)
            or bundle.get("domain_id") != domain_id
            or bundle.get("topic_id") != topic_id
            or type(bundle.get("schema_version")) is not int
            or bundle["schema_version"] != 1
            or type(bundle.get("base_revision")) is not int
            or bundle["base_revision"] < 1
            or type(bundle.get("analysis_revision")) is not int
            or bundle["analysis_revision"] > domain["revision"]
            or bundle["analysis_revision"] != bundle["base_revision"] + 1
            or bundle.get("review_state") != "applied"
        ):
            raise ValueError("An ontology bundle belongs to another domain, topic or revision.")
        model = DomainModel.model_validate(bundle["model"])
        graphs = []
        inventory = {}
        for record in bundle["sources"]:
            graph = SourceGraph.model_validate({k: record[k] for k in SourceGraph.model_fields})
            if graph.source_id in inventory:
                raise ValueError("Duplicate source in the pinned corpus.")
            capture = _check_quotes(conn, domain_id, graph)
            header = {k: record[k] for k in ("source_id", "title", "url", "passage_count", "sha256")}
            if not graph.sha256 and "metadata_sha256" in record:
                header["metadata_sha256"] = record["metadata_sha256"]
            if graph.sha256:
                doc, _ = capture
                if header["url"] != doc["url"] or header["passage_count"] != doc["passage_count"]:
                    raise ValueError("The pinned ontology source metadata differs from its document.")
            elif header["passage_count"] != 0 or graph.source_id not in assigned_sources:
                raise ValueError(
                    "An uncaptured source must be assigned to this domain and contain no passages."
                )
            graphs.append(graph)
            inventory[graph.source_id] = header
        labels = {s["id"]: s["label"] for s in bundle["subjects"]}
        if labels.keys() - assigned_subjects.keys():
            raise ValueError("The ontology refers to a subject outside its target domain.")
        checked = _bundle(domain_id, topic_id, bundle["base_revision"], model, graphs, inventory, labels)
        if model.schema_review is not None:
            _check_schema_on_commit(checked)
        _check_specimens_on_commit(checked)
        if _json(checked) != _json(bundle):
            raise ValueError("The ontology scope, coverage or summaries disagree with its evidence.")
        conn.execute(
            "INSERT INTO ontology_analyses VALUES (?,?,?,?,?)",
            (domain_id, topic_id, bundle["analysis_revision"], model.title, _json(checked)),
        )
        for graph in graphs:
            raw = _stage_value(graph, inventory[graph.source_id])
            conn.execute(
                "INSERT INTO ontology_stages VALUES (?,?,?,?,?)",
                (domain_id, topic_id, graph.source_id, _digest(raw), _json(raw)),
            )


def _corpus_changes(sources, inventory):
    original = {s["source_id"]: s for s in sources}
    changes = []
    for key in sorted(original.keys() | inventory.keys()):
        old, new = original.get(key), inventory.get(key)
        if old is None:
            action = "added"
        elif new is None:
            action = "removed"
        elif (old["sha256"], old["url"], old.get("metadata_sha256")) != (
            new["sha256"],
            new["url"],
            new.get("metadata_sha256"),
        ):
            action = "changed"
        else:
            continue
        changes.append(
            {
                "source_id": key,
                "change": action,
                "previous_sha256": old["sha256"] if old else None,
                "current_sha256": new["sha256"] if new else None,
            }
        )
    return changes


def _source_citation_counts(source):
    """Summarize citations on source-local statements within this captured version."""
    locators = set()
    counts = {}
    for kind in ("concepts", "relations", "observations"):
        cited = [row["locator"] for row in source.get(kind, ()) if row.get("locator") and row.get("quote")]
        counts[kind] = len(cited)
        locators.update(cited)
    return {"cited_passage_count": len(locators), "citations_by_kind": counts}


def _source_header(source):
    header = {k: source[k] for k in ("source_id", "sha256", "title", "url", "status", "note", "passage_count") if k in source}
    return {**header, **_source_citation_counts(source)}


def _evidence_state(evidence):
    states = {o["state"] for o in evidence}
    if "absent" in states and len(states) > 1:
        return "conflict"
    if "present" in states:
        return "present"
    return next(iter(states), "unknown")


def _cells(subjects, observations):
    cells = []
    for subject in subjects:
        evidence = observations.get(subject["id"], [])
        state = _evidence_state(evidence)
        cells.append(
            {
                "subject_id": subject["id"],
                "subject_label": subject["label"],
                "state": state,
                "scope_review_required": state == "conflict",
                "observations": evidence,
            }
        )
    return cells


def _pattern_detail(bundle, concept_id):
    pattern = next((p for p in bundle["patterns"] if p["id"] == concept_id), None)
    if pattern is None:
        raise ValueError("The applied topic does not contain that canonical concept.")
    sources = {s["source_id"]: s for s in bundle["sources"]}
    mappings = []
    observations = defaultdict(list)
    for m in bundle["model"]["mappings"]:
        if m["canonical_id"] != concept_id:
            continue
        s = sources[m["source_id"]]
        local = next(c for c in s["concepts"] if c["id"] == m["local_id"])
        provenance = {
            "source_title": s["title"],
            "source_url": s["url"],
            "sha256": s["sha256"],
            "source_id": s["source_id"],
        }
        mappings.append(
            {
                **m,
                **provenance,
                "local_label": local["label"],
                "definition": local["definition"],
                "locator": local["locator"],
                "quote": local["quote"],
            }
        )
        if m["match"] in IDENTITY:
            for obs in s["observations"]:
                if obs["local_id"] == m["local_id"]:
                    observations[obs["subject_id"]].append({**obs, **provenance})
    return {"pattern": pattern, "mappings": mappings, "cells": _cells(bundle["subjects"], observations)}


def _subject_detail(bundle, subject_id):
    subject = next((s for s in bundle["subjects"] if s["id"] == subject_id), None)
    if subject is None:
        raise ValueError("This model does not contain that comparison subject.")
    identities = {
        (m["source_id"], m["local_id"]): m["canonical_id"]
        for m in bundle["model"]["mappings"]
        if m["match"] in IDENTITY
    }
    by_concept = defaultdict(list)
    for source in bundle["sources"]:
        for obs in source["observations"]:
            key = (source["source_id"], obs["local_id"])
            if obs["subject_id"] == subject_id and key in identities:
                by_concept[identities[key]].append(obs)
    patterns = []
    for pattern in bundle["patterns"]:
        evidence = by_concept[pattern["id"]]
        state = _evidence_state(evidence)
        patterns.append(
            {
                **pattern,
                "state": state,
                "scope_review_required": state == "conflict",
                "observation_count": len(evidence),
            }
        )
    return {"subject": subject, "patterns": patterns}


def read_domain_ontology(
    store,
    domain_id,
    topic_id,
    view="summary",
    source_id=None,
    concept_id=None,
    revision=None,
    part_id=None,
    proposal_id=None,
    subject_id=None,
):
    domains._id(topic_id)
    if view not in {
        "summary",
        "sources",
        "source",
        "staged_source",
        "patterns",
        "pattern",
        "subject",
        "relations",
        "model",
        "alignment_part",
        "specimen_validation",
        "schema_validation",
    }:
        raise ValueError("Unknown ontology view.")
    if view in {"source", "staged_source"}:
        domains._id(source_id)
    if view == "pattern":
        domains._id(concept_id)
    if view == "subject":
        domains._id(subject_id)
    if view == "alignment_part":
        domains._id(part_id)
    if proposal_id is not None and (revision is not None or view in {"alignment_part", "staged_source"}):
        raise ValueError("Select either a proposal, a staged record or an applied revision.")
    if revision is not None and (
        type(revision) is not int or revision < 1 or view in {"staged_source", "alignment_part"}
    ):
        raise ValueError("Use a positive applied analysis revision for historical reads.")
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        if view == "alignment_part":
            part = conn.execute(
                """SELECT digest,part,pins FROM ontology_alignment_parts
                                 WHERE domain_id=? AND topic_id=? AND part_id=?""",
                (domain_id, topic_id, part_id),
            ).fetchone()
            if part is None:
                raise ValueError("The topic does not contain this alignment batch.")
            return {
                "domain_id": domain_id,
                "domain_revision": domain["revision"],
                "topic_id": topic_id,
                "part_id": part_id,
                "digest": part["digest"],
                "part": json.loads(part["part"]),
                "source_pins": json.loads(part["pins"]),
            }
        inventory = _inventory(conn, domain_id)
        latest = _latest_revision(conn, domain_id, topic_id)
        selected = revision if revision is not None else latest
        row = conn.execute(
            "SELECT bundle FROM ontology_analyses WHERE domain_id=? AND topic_id=? AND revision=?",
            (domain_id, topic_id, selected),
        ).fetchone()
        if revision is not None and row is None:
            raise ValueError("This domain/topic has no analysis at that revision.")
        result = {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "domain_revision": domain["revision"],
            "analysis_revision": selected,
            "latest_analysis_revision": latest,
        }
        if proposal_id is not None:
            row = conn.execute(
                """SELECT * FROM ontology_proposals WHERE domain_id=? AND topic_id=? AND id=?""",
                (domain_id, topic_id, proposal_id),
            ).fetchone()
            if row is None:
                raise ValueError("No such proposal in this domain and topic.")
            stages = _staged(conn, domain_id, topic_id, inventory)
            draft_digest = _draft_digest(
                conn, domain_id, topic_id, stages, row["draft_digest"].startswith("parts:")
            )
            result.update(
                proposal_id=proposal_id,
                analysis_revision=row["applied_revision"],
                draft_changed=draft_digest != row["draft_digest"],
                revision_changed=domain["revision"] != row["base_revision"],
            )
        if not row or view == "staged_source":
            stages = _staged(conn, domain_id, topic_id, inventory)
            pending = _manifest_rows(inventory, stages)
            result.update(
                coverage=_coverage(pending),
                review_state="draft",
                stale=False,
                changed_sources=[],
                subjects=[],
                questions=[],
                stats={},
                title=topic_id,
                scope="",
                base_revision=None,
            )
            if view in {"source", "staged_source"}:
                if source_id not in inventory:
                    raise ValueError("The source is outside this domain's inventory.")
                header = next(s for s in pending if s["source_id"] == source_id)
                graph = stages.get(source_id, (None, {}))[1]
                result["source"] = {
                    "concepts": [],
                    "relations": [],
                    "observations": [],
                    "mappings": [],
                    **header,
                    **graph,
                }
            elif view == "sources":
                result["sources"] = [
                    {**header, **_source_citation_counts(stages.get(header["source_id"], (None, {}))[1])}
                    for header in pending
                ]
            elif view in {"patterns", "relations"}:
                result[view] = []
            elif view in {"pattern", "subject", "model", "specimen_validation", "schema_validation"}:
                raise ValueError("This topic does not have an applied ontology yet.")
            return result
        bundle = json.loads(row["bundle"])
        if proposal_id is not None and result["analysis_revision"] is None:
            bundle.update(review_state="proposed", analysis_revision=None)
    changes = _corpus_changes(bundle["sources"], inventory)
    model = bundle["model"]
    validation = {
        **(bundle.get("specimen_validation") or _specimen_summary(bundle)),
        "analysis_revision": result["analysis_revision"],
    }
    result.update(
        review_state=bundle["review_state"],
        base_revision=bundle["base_revision"],
        title=model["title"],
        scope=model["scope"],
        questions=model["questions"],
        subjects=bundle["subjects"],
        stats=bundle["stats"],
        specimen_validation=validation,
        schema_validation=bundle.get("schema_validation") or schema_summary(bundle),
        coverage=bundle["coverage"],
        stale=bool(changes),
        changed_sources=changes,
    )
    if "schema_publication" in bundle:
        result["schema_publication"] = bundle["schema_publication"]
    if view == "sources":
        result["sources"] = [_source_header(s) for s in bundle["sources"]]
    elif view == "source":
        source = next((s for s in bundle["sources"] if s["source_id"] == source_id), None)
        if source is None:
            raise ValueError("No such source in this applied model.")
        result["source"] = {
            **source,
            "mappings": [m for m in model["mappings"] if m["source_id"] == source_id],
        }
    elif view == "patterns":
        result["patterns"] = bundle["patterns"]
    elif view == "pattern":
        result.update(_pattern_detail(bundle, concept_id))
    elif view == "subject":
        result.update(_subject_detail(bundle, subject_id))
    elif view == "relations":
        result["relations"] = model["relations"]
    elif view == "model":
        result["model"] = bundle
    elif view == "specimen_validation":
        checks = validate_specimens(bundle, model.get("specimen_cases", []))
        result["specimen_validation"] = {k: v for k, v in checks.items() if k != "rows"}
        result["specimen_results"] = checks["rows"]
    elif view == "schema_validation":
        audit = schema_audit(bundle)
        result["schema_validation"] = {k: v for k, v in audit.items() if k != "rows"}
        result["schema_issues"] = audit["rows"]
    return result
