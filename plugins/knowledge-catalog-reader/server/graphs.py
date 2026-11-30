"""Project the reviewed ontology of one exact Google editorial analysis record."""

from collections import Counter
import json
import re

from ontology_projection.domain_rdf_graph import connected_groups, project_graph
from ontology_projection.domain_schema_review import SchemaReview, publication_review, relation_key, schema_audit
from reader import DOMAIN_ID
from records import read_catalog_value


def _check_scope(value, domain, topic):
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if item.get("domain_id", domain) != domain or item.get("topic_id", topic) != topic:
                raise ValueError("The analysis contains a pin to a different domain or topic.")
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)


def _unique(rows, key):
    if not isinstance(rows, list):
        raise ValueError("The analysis requires a list of records.")
    keys = [key(row) for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("The analysis contains conflicting or duplicate identifiers.")
    return set(keys)


def _concept_id(row):
    key = row["id"]
    if not isinstance(key, str) or not DOMAIN_ID.fullmatch(key):
        raise ValueError("The analysis contains an invalid concept ID.")
    for field, maximum in (("label", 512), ("definition", 4096)):
        value = row[field]
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValueError("A concept needs a label and a definition.")
    return key


def _bundle(value, domain, topic):
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError("The analysis is missing its model, sources, subjects or patterns.")
    model, sources, subjects, patterns = value
    if not isinstance(model, dict) or not isinstance(sources, list):
        raise ValueError("The analysis has no source-aligned model.")
    if subjects is None:
        subjects = []
    if patterns is not None and not isinstance(patterns, list):
        raise ValueError("The analysis has an invalid pattern inventory.")
    _unique(model["concepts"], _concept_id)
    _unique(model["relations"], relation_key)
    _unique(model["mappings"], lambda x: (x["source_id"], x["local_id"], x["canonical_id"]))
    _unique(sources, lambda x: x["source_id"])
    labels = _unique(subjects, lambda x: x["id"])
    referenced = {c["subject_id"] for c in model.get("specimen_cases") or []}
    referenced.update(o["subject_id"] for s in sources for o in s.get("observations", []))
    if set(model.get("subjects", [])) != labels or referenced - labels:
        raise ValueError("The analysis is missing its declared specimen identities.")
    for source in sources:
        _unique(source.get("concepts", []), _concept_id)
        _unique(source.get("relations", []), relation_key)
        if any(not isinstance(edge.get(field), str)
               for edge in source.get("relations", []) for field in ("quote", "locator")):
            raise ValueError("A source relation requires a textual quote and locator.")
    # The four-part editorial value does not store the source analysis revision.
    # The outer Google domain revision pins this read and is reported separately.
    return {"domain_id": domain, "topic_id": topic, "analysis_revision": None,
            "model": model, "sources": sources, "subjects": subjects, "patterns": patterns}


def _project(bundle):
    review = bundle["model"].get("schema_review")
    aliases = set()
    if review is not None:
        decisions = SchemaReview.model_validate(review)
        specimens = {d.id for d in decisions.concepts if d.role == "specimen"}
        for concept in bundle["model"]["concepts"]:
            if concept["id"] in specimens:
                aliases.update((concept["id"], concept["label"]))
    audit = schema_audit(bundle, aliases=aliases)
    summary = {k: v for k, v in audit.items() if k != "rows"}
    if audit["status"] != "passed":
        summary["issue_counts"] = dict(Counter(r["code"] for r in audit["rows"]))
        return {"state": "graph_unavailable", "reason": "unreviewed" if review is None else "schema_review_failed",
                "schema_review": summary}
    publication = publication_review(bundle)
    if publication["status"] != "passed":
        return {"state": "graph_unavailable", "reason": "unwitnessed_relations", "schema_review": summary,
                "invalid_relation_count": len(publication["invalid_relations"])}
    graph = project_graph(bundle, layer="schema", include_evidence=True)
    for edge in graph["edges"]:
        witnesses = edge.pop("evidence")
        edge["passage_previews"] = [
            {"source_id": w["source_id"], "source_title": w["source_title"], "sha256": w["sha256"],
             "locator": w["locator"], "quote": w["quote"][:400], "quote_truncated": len(w["quote"]) > 400,
             "source_url": w["source_url"]} for w in witnesses[:3]]
    graph["summary"] = {"node_count": len(graph["nodes"]), "edge_count": len(graph["edges"]),
                        "omitted_node_count": len(graph["omitted_nodes"]),
                        "predicate_count": len({r["predicate"] for r in graph["edges"]}),
                        "connected_component_count": len(connected_groups(graph))}
    # Preserve the projector's review roles and provenance. Approval belongs to the
    # analysis record; extended input fields must not add approval claims to nodes.
    graph["nodes"] = [{k: n[k] for k in ("id", "label", "definition", "role", "iri", "group_id", "degree")}
                      for n in graph["nodes"]]
    if not graph["edges"]:
        return {"state": "graph_unavailable", "reason": "no_witnessed_connections", "schema_review": summary,
                "graph": graph}
    return {"state": "ontology_graph", "graph": graph, "schema_review": summary}


def _pane_page(identity, result, offset):
    """Transport just the native pane's fields, in compact pages of one verified graph."""
    domain = {key: identity["domain"][key] for key in ("id", "project", "location", "reference", "selected_publication")
              if key in identity["domain"]}
    scope = {key: identity[key] for key in ("content_key", "origin", "revision", "status", "approval_status", "approval_scope", "topic_id")}
    scope.update(domain=domain, state=result["state"])
    if result["state"] != "ontology_graph":
        return {**scope, "reason": result["reason"]}
    graph = result["graph"]
    nodes, edges = graph["nodes"], graph["edges"]
    total = len(nodes) + len(edges)
    if offset >= total:
        raise ValueError("The graph page is outside this projection.")
    page = {"nodes": [], "edges": [], "domain_id": graph["domain_id"], "topic_id": graph["topic_id"]}
    used = 0
    for index in range(offset, total):
        is_node = index < len(nodes)
        row = nodes[index] if is_node else edges[index - len(nodes)]
        keys = ("id", "label", "definition") if is_node else ("from_id", "predicate", "to_id")
        item = {key: row[key] for key in keys}
        size = len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if used and used + size > 10000:
            break
        page["nodes" if is_node else "edges"].append(item)
        used += size
    end = offset + len(page["nodes"]) + len(page["edges"])
    return {**scope, "graph": page, "projection": {"kind": "pane", "offset": offset,
            "next_offset": end if end < total else None, "node_count": len(nodes), "edge_count": len(edges),
            "sha256": identity["storage"]["sha256"]}}


async def read_catalog_graph(call, reference, content_key, revision, status, origin="google", project=None,
                             expected_publication=None, projection="full", offset=0):
    """Read one SHA-256-verified analysis and project its witnessed, reviewed schema graph."""
    if projection not in ("full", "pane") or type(offset) is not int or offset < 0 or (projection == "full" and offset):
        raise ValueError("Choose the full graph or a pane page with a nonnegative offset.")
    match = re.fullmatch(r"topic/([a-z][a-z0-9-]{0,62})/analysis", content_key) if isinstance(content_key, str) else None
    if not match:
        raise ValueError("Select the exact topic/<topic-id>/analysis content key.")
    row = await read_catalog_value(call, reference, content_key, revision, status, origin, project,
                                   expected_publication=expected_publication)
    if row["state"] != "ready":
        return row
    if row.get("category") != "analysis":
        raise ValueError("The selected record is not an ontology analysis.")
    identity = {k: row[k] for k in ("domain", "content_key", "origin", "revision", "approval_status",
                                    "approved_revision", "change", "catalog_entry") if k in row}
    identity.update(status=row["approval_status"], approval_scope="analysis_record", topic_id=match[1],
                    storage={**row["storage"], "sha256": row.get("content_sha256")})
    if row["value_state"] != "available":
        return {**identity, "state": "graph_unavailable", "reason": row["value_state"]}
    domain = row["domain"]["id"]
    _check_scope(row["value"], domain, match[1])
    try:
        result = _project(_bundle(row["value"], domain, match[1]))
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        # A legacy or malformed editorial payload remains available from read_catalog_record.
        return {**identity, "state": "graph_unavailable", "reason": "invalid_analysis"}
    return _pane_page(identity, result, offset) if projection == "pane" else {**identity, **result}
