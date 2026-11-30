"""Keep reusable domain terminology separate from scoped specimens and observations."""

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Id = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
Reason = Annotated[str, Field(min_length=1, max_length=4096)]
Name = Annotated[str, Field(min_length=1, max_length=512)]


class _Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    reason: Reason


class ConceptDecision(_Decision):
    id: Id
    role: Literal["schema", "specimen", "observation"]


class RelationDecision(_Decision):
    from_id: Id
    predicate: Id
    to_id: Id
    role: Literal["schema", "observation"]


class SchemaReview(BaseModel):
    """Account for every canonical resource and directed assertion in the topic."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    aliases: list[Name] = Field(
        default_factory=list, description="Additional concrete names and aliases in this domain."
    )
    concepts: list[ConceptDecision]
    relations: list[RelationDecision]


def relation_key(edge):
    return edge["from_id"], edge["predicate"], edge["to_id"]


def _words(value):
    text = unicodedata.normalize("NFKC", value)
    # Preserve identifier boundaries before case folding ("OllamaService", "APIClient").
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return {" ".join(re.findall(r"[^\W_]+", variant.casefold())) for variant in (text, split)}


def _matches(text, aliases):
    hits = set()
    for normalized in _words(text):
        padded = " " + normalized + " "
        hits.update(a for a in aliases if " " + a + " " in padded)
        hits.update(re.findall(r"\bspecimen (?:[a-z]|[0-9]+)\b", normalized))
    return sorted(hits)


def schema_audit(bundle, *, aliases=()):
    """Run the same complete gate for a legacy audit, a new proposal, and its commit."""
    model = bundle["model"]
    review = model.get("schema_review")
    terms = {c["id"]: c for c in model["concepts"]}
    edges = {relation_key(r): r for r in model["relations"]}
    rows = []

    def issue(kind, identity, code, message):
        rows.append({"kind": kind, "id": identity, "code": code, "message": message})

    names = set(aliases) | set((review or {}).get("aliases", []))
    for subject in bundle.get("subjects", []):
        names.update((subject["id"], subject["label"]))
    names = {v for s in names for v in _words(s) if v}

    def detect(kind, key, fields):
        for field, value in fields:
            hits = _matches(value, names)
            if hits:
                issue(kind, key, "specimen_name", f"{field} refers to a specimen: {', '.join(hits)}.")

    concept_roles = {}
    edge_roles = {}
    if review is None:
        issue(
            "review",
            "schema",
            "missing_review",
            "Classify every canonical concept and relationship before applying this analysis.",
        )
    else:
        for decisions, expected, roles, kind, key_of in (
            (review["concepts"], terms, concept_roles, "concept", lambda c: c["id"]),
            (review["relations"], edges, edge_roles, "relation", relation_key),
        ):
            for decision in decisions:
                key = key_of(decision)
                label = ":".join(key) if isinstance(key, tuple) else key
                if key in roles:
                    issue(kind, label, "duplicate_decision", "Multiple decisions identify the same resource.")
                if key not in expected:
                    issue(
                        kind,
                        label,
                        "unknown_resource",
                        "The classified resource is outside this topic model.",
                    )
                roles[key] = decision["role"]
            for key in sorted(expected.keys() - roles.keys()):
                issue(
                    kind,
                    ":".join(key) if isinstance(key, tuple) else key,
                    "missing_decision",
                    "This resource needs a schema or scoped-data decision.",
                )
    for key, term in terms.items():
        if concept_roles.get(key, "schema") == "schema":
            detect("concept", key, [(f, term[f]) for f in ("id", "label", "definition")])
    for key in edges:
        if edge_roles.get(key) == "schema":
            if any(concept_roles.get(endpoint) != "schema" for endpoint in (key[0], key[2])):
                issue(
                    "relation",
                    ":".join(key),
                    "scoped_endpoint",
                    "A schema relation must connect two reviewed schema concepts.",
                )
            detect("relation", ":".join(key), [("predicate", key[1])])
    for group in model.get("report_groups", []):
        if any(concept_roles.get(key, "schema") == "schema" for key in group["concepts"]):
            detect("group", group["id"], [(f, group[f]) for f in ("id", "label", "definition")])
    if review is not None:
        detect("review", "schema", [("title", model["title"])])
    counts = Counter(concept_roles.values())
    return {
        "status": "unreviewed" if review is None else "failed" if rows else "passed",
        "concepts_total": len(terms),
        "relations_total": len(edges),
        "schema_concepts": counts["schema"],
        "schema_relations": sum(v == "schema" for v in edge_roles.values()),
        "specimen_concepts": counts["specimen"],
        "observation_concepts": counts["observation"],
        "observation_relations": sum(v == "observation" for v in edge_roles.values()),
        "issue_count": len(rows),
        "rows": rows,
    }


def schema_summary(bundle):
    return {k: v for k, v in schema_audit(bundle).items() if k != "rows"}


def schema_model(bundle):
    """Return the schema projection; keep historical, pre-review applied releases available."""
    model = bundle["model"]
    review = model.get("schema_review")
    if review is None and bundle.get("review_state") != "proposed":
        return model
    validated = review is not None and schema_audit(bundle)["status"] == "passed"
    nodes = {c["id"] for c in review["concepts"] if c["role"] == "schema"} if validated else set()
    edges = {relation_key(e) for e in review["relations"] if e["role"] == "schema"} if validated else set()
    return {
        **model,
        "concepts": [c for c in model["concepts"] if c["id"] in nodes],
        "relations": [e for e in model["relations"] if relation_key(e) in edges],
        "map_focus": [key for key in model.get("map_focus", []) if key in nodes],
        "report_groups": [
            {**g, "concepts": members}
            for g in model.get("report_groups", [])
            if (members := [key for key in g["concepts"] if key in nodes])
        ],
    }


PUBLICATION_POLICY = "connected-schema-v1"


def _stage_id(source):
    fields = ("source_id", "sha256", "status", "note", "concepts", "relations", "observations")
    material = {key: source[key] for key in fields if key in source}
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _within_scope(row, bundle):
    return all(row.get(k, bundle.get(k)) == bundle.get(k) for k in ("domain_id", "topic_id"))


def _matches_pin(row, source, bundle):
    return (
        _within_scope(row, bundle)
        and all(row.get(k, source[k]) == source[k] for k in ("source_id", "sha256"))
        and ("stage_id" not in row or row["stage_id"] == _stage_id(source))
    )


def _pinned_sources(bundle):
    return (
        s
        for s in bundle.get("sources", [])
        if s.get("status") == "analyzed"
        and _within_scope(s, bundle)
        and re.fullmatch(r"[a-f0-9]{64}", s.get("sha256") or "")
        and ("stage_id" not in s or s["stage_id"] == _stage_id(s))
    )


def source_relation_witnesses(bundle):
    """Index resolved local source assertions for this domain and topic revision."""
    witnesses = {}
    for source in _pinned_sources(bundle):
        sid = source["source_id"]
        terms = {c["id"] for c in source.get("concepts", []) if _matches_pin(c, source, bundle)}
        for edge in source.get("relations", []):
            if (
                edge["from_id"] in terms
                and edge["to_id"] in terms
                and _matches_pin(edge, source, bundle)
                and str(edge.get("locator") or "").strip()
                and str(edge.get("quote") or "").strip()
            ):
                witnesses[sid, *relation_key(edge)] = {
                    **edge,
                    "source_id": sid,
                    "source_title": source.get("title") or sid,
                    "source_url": source.get("url") or "",
                    "sha256": source["sha256"],
                }
    return witnesses


def canonical_relation_evidence(bundle):
    """Resolve each claimed arrow against its cited, aligned source endpoints in this scope."""
    model = bundle["model"]
    witnesses = source_relation_witnesses(bundle)
    source_terms = {}
    pins = {}
    for source in _pinned_sources(bundle):
        sid = source["source_id"]
        pins[sid] = source
        for term in source.get("concepts", []):
            if _matches_pin(term, source, bundle):
                source_terms[sid, term["id"]] = (source["sha256"], term)
    identity = defaultdict(set)
    for mapping in model.get("mappings", []):
        key = mapping["source_id"], mapping["local_id"]
        if (
            mapping["match"] in {"exact", "equivalent"}
            and key in source_terms
            and _matches_pin(mapping, pins[key[0]], bundle)
        ):
            identity[key].add(mapping["canonical_id"])
    supported = {}
    for edge in model["relations"]:
        a, predicate, b = key = relation_key(edge)
        refs = edge.get("evidence", [])
        if _within_scope(edge, bundle) and refs and all(
            (r["source_id"], *relation_key(r)) in witnesses
            and _matches_pin(r, pins[r["source_id"]], bundle)
            and r["predicate"] == predicate
            and identity[r["source_id"], r["from_id"]] == {a}
            and identity[r["source_id"], r["to_id"]] == {b}
            for r in refs
        ):
            supported[key] = [witnesses[r["source_id"], *relation_key(r)] for r in refs]
    return source_terms, supported


def publication_review(bundle):
    """Resolve the witnesses for publishable neighbor relations and identify working terms."""
    reviewed = schema_model(bundle)
    model = bundle["model"]
    nodes = {c["id"] for c in reviewed["concepts"]} if model.get("schema_review") else set()
    source_terms, supported = canonical_relation_evidence(bundle)
    connected = set()
    verified = set()
    invalid = []
    for edge in reviewed["relations"] if nodes else ():
        a, predicate, b = key = relation_key(edge)
        if key not in supported:
            invalid.append({"from_id": a, "predicate": predicate, "to_id": b})
            continue
        verified.add(key)
        if a != b:
            connected.update((a, b))

    working = nodes - connected
    alignments = defaultdict(list)
    for m in model.get("mappings", []):
        cid = m["canonical_id"]
        item = source_terms.get((m["source_id"], m["local_id"]))
        if cid in working and item:
            sha, term = item
            alignments[cid].append(
                {
                    "source_id": m["source_id"],
                    "sha256": sha,
                    "local_id": m["local_id"],
                    "match": m["match"],
                    "locator": term["locator"],
                    "quote": term["quote"],
                }
            )
    return {
        "policy": PUBLICATION_POLICY,
        "status": "failed" if invalid else schema_audit(bundle)["status"],
        "published_concepts": len(connected),
        "published_relations": sum(a in connected and b in connected for a, _, b in verified),
        "withheld_concepts": [
            {
                "id": cid,
                "reason": "No witnessed relation to a different reviewed schema concept.",
                "alignments": sorted(alignments[cid], key=lambda m: (m["source_id"], m["local_id"])),
            }
            for cid in sorted(working)
        ],
        "invalid_relations": invalid,
    }


def published_schema_model(bundle, *, publication=None):
    """Keep sourced reflexive assertions only for classes with an independent neighbor."""
    projected = schema_model(bundle)
    review = publication if publication is not None else publication_review(bundle)
    withheld = {c["id"] for c in review["withheld_concepts"]}
    nodes = {c["id"] for c in projected["concepts"]} - withheld if review["status"] == "passed" else set()
    return {
        **projected,
        "concepts": [c for c in projected["concepts"] if c["id"] in nodes],
        "relations": [r for r in projected["relations"] if r["from_id"] in nodes and r["to_id"] in nodes],
        "map_focus": [cid for cid in projected.get("map_focus", []) if cid in nodes],
        "report_groups": [
            {**g, "concepts": members}
            for g in projected.get("report_groups", [])
            if (members := [cid for cid in g["concepts"] if cid in nodes])
        ],
    }


def publication_summary(bundle, *, publication=None):
    result = publication if publication is not None else publication_review(bundle)
    return {**result, "withheld_concepts": [r["id"] for r in result["withheld_concepts"]]}
