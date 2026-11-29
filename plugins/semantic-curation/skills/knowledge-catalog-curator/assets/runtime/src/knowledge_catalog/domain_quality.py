"""Read domain vocabulary, classification and citation checks from a single catalog revision."""

import hashlib
import json
import unicodedata
from collections import Counter, defaultdict

from .domain_glossary_support import glossary_support
from .domain_ontology import current_ontology_models
from .domain_rdf_graph import project_graph
from .domain_schema_review import schema_model
from .domains import _revision


def _label(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _cited_documents(conn, domain_id):
    rows = conn.execute(
        """SELECT d.source_id,d.sha256,d.current,d.passages FROM domain_documents d
           WHERE d.domain_id=? AND EXISTS (
             SELECT 1 FROM semantic_evidence e WHERE e.domain_id=d.domain_id AND e.source_id=d.source_id
             AND e.sha256=d.sha256 AND e.kind IN ('glossary','taxonomy','ontology'))""",
        (domain_id,),
    )
    docs = {}
    for row in rows:
        passages = json.loads(row["passages"])
        body = "\n\n".join(p["text"] for p in passages).encode("utf-8")
        docs[row["source_id"], row["sha256"]] = (
            bool(row["current"]), {p["locator"]: p["text"] for p in passages},
            hashlib.sha256(body).hexdigest() == row["sha256"],
        )
    return docs


def _check_record(item, documents):
    ev = item.get("evidence") or {}
    pin = ev.get("source_id"), ev.get("sha256")
    doc = documents.get(pin)
    if not ev:
        status = "uncited"
    elif doc is None:
        status = "missing_document_version"
    elif not doc[2]:
        status = "document_digest_mismatch"
    elif ev.get("locator") not in doc[1]:
        status = "missing_locator"
    elif not ev.get("quote") or ev["quote"] not in doc[1][ev["locator"]]:
        status = "quotation_mismatch"
    else:
        status = "verbatim"
    return {
        "id": item["id"],
        "label": item["title"],
        "subtype": item["subtype"],
        "has_definition": bool((item.get("description") or "").strip()),
        "citation_status": status,
        "source_id": pin[0],
        "sha256": pin[1],
        "locator": ev.get("locator"),
        "source_is_current": doc[0] if doc is not None else None,
    }


def read_domain_quality(store, domain_id, expected_revision=None, area="overview", offset=0, limit=20):
    """Return additive measurements; verified quotations still need editorial interpretation."""
    if area not in {"overview", "glossary", "taxonomy", "ontology"}:
        raise ValueError("Choose overview, glossary, taxonomy or ontology.")
    if offset < 0 or not 1 <= limit <= 40:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 40.")
    with store._transaction() as conn:
        snapshot = store._snapshot(conn, domain_id)
        domain = snapshot["domain"]
        if expected_revision is not None:
            _revision(domain, expected_revision)
        documents = _cited_documents(conn, domain_id)
        models = current_ontology_models(conn, domain_id)
        supporting = glossary_support(conn, domain_id)
    labels = defaultdict(list)
    topics = []
    for topic, bundle in models.items():
        model = schema_model(bundle)
        graph = project_graph(bundle, include_evidence=False)
        hashes = [s["sha256"] for s in bundle["sources"] if s.get("sha256")]
        for concept in model["concepts"]:
            labels[_label(concept["label"])].append({"topic_id": topic, "concept_id": concept["id"]})
        hierarchy = [e for e in model["relations"] if e["predicate"] in {"is-a", "is_a"}]
        topics.append(
            {
                "topic_id": topic,
                "analysis_revision": bundle["analysis_revision"],
                "schema_review": (bundle.get("schema_validation") or {}).get("status", "unreviewed"),
                "assigned_sources": len(bundle["sources"]),
                "captured_sources": len(hashes),
                "distinct_captured_texts": len(set(hashes)),
                "relationships_with_repeated_document_text": sum(
                    e["document_content_count"] < e["source_count"] for e in graph["edges"]
                ),
                "concepts": len(model["concepts"]),
                "visible_concepts": len(graph["nodes"]),
                "omitted_concepts": len(graph["omitted_nodes"]),
                "visible_relationships": len(graph["edges"]),
                "relationships": len(model["relations"]),
                "is_a_edges": len(hierarchy),
                "concepts_in_is_a_edges": len({e[k] for e in hierarchy for k in ("from_id", "to_id")}),
                "editorial_groups": len(model.get("report_groups", [])),
                "questions": len(model.get("questions", [])),
                "specimen_cases": len(model.get("specimen_cases", [])),
            }
        )
    records = {k: [] for k in ("glossary", "taxonomy", "ontology")}
    for item in snapshot["items"]:
        kind = item["kind"]
        if kind not in records:
            continue
        row = _check_record(item, documents)
        ev = item.get("evidence") or {}
        if kind == "glossary":
            row["same_label_in_schema"] = labels.get(_label(item["title"]), [])
            evidence = supporting.get(item["id"], {})
            row["supporting_claims"] = len({c["claim_id"] for c in evidence.get("supporting_passages", [])})
            row["supporting_passages"] = len(evidence.get("supporting_passages", []))
            row["support_review_issues"] = len(evidence.get("review_issues", []))
        elif kind == "taxonomy":
            row["broader_id"] = ev.get("target_id") if ev.get("relation") == "broader" else None
            row["is_subject_assessment"] = bool(item.get("assessment"))
        elif kind == "ontology":
            row["is_a_id"] = ev.get("target_id") if ev.get("relation") == "is_a" else None
        records[kind].append(row)
    summary = {}
    for kind, rows in records.items():
        summary[kind] = {
            "catalog_records": len(rows),
            "with_definition": sum(r["has_definition"] for r in rows),
            "citations": dict(sorted(Counter(r["citation_status"] for r in rows).items())),
            "older_source_versions": sum(r["source_is_current"] is False for r in rows),
            "by_subtype": dict(sorted(Counter(r["subtype"] or "Unspecified" for r in rows).items())),
        }
    summary["glossary"]["records_with_same_label_in_schema"] = sum(
        bool(r["same_label_in_schema"]) for r in records["glossary"]
    )
    for metric in ("supporting_claims", "supporting_passages", "support_review_issues"):
        summary["glossary"][metric] = sum(r[metric] for r in records["glossary"])
    summary["taxonomy"]["subject_assessments"] = sum(r["is_subject_assessment"] for r in records["taxonomy"])
    summary["taxonomy"]["broader_edges"] = sum(bool(r["broader_id"]) for r in records["taxonomy"])
    summary["ontology"]["is_a_edges"] = sum(bool(r["is_a_id"]) for r in records["ontology"])
    result = {
        "domain_id": domain_id,
        "domain_revision": domain["revision"],
        "topics": topics,
        "catalog": summary,
        "interpretation": "Verbatim checks locate quotations in their captured document versions. Same-label matches are lexical candidates. Subtypes and subject assessments identify what the taxonomy count includes.",
    }
    if area == "overview":
        return result
    rows = sorted(records[area], key=lambda r: (_label(r["label"]), r["id"]))
    end = offset + limit
    return {
        **result,
        "area": area,
        "rows": rows[offset:end],
        "total": len(rows),
        "offset": offset,
        "next_offset": end if end < len(rows) else None,
    }
