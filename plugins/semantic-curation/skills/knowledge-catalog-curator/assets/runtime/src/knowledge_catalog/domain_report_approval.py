"""Project a revision's approval decisions before constructing PDF links, examples or diagrams."""

from .domain_schema_review import canonical_relation_evidence, relation_key


def _record_key(item):
    return f"record/{item['kind']}/{item['id']}"


def _scoped_topic(bundle, topic_entries, approved_sources, *, include_pending):
    topic = bundle["topic_id"]
    model = bundle["model"]

    def status(key, fallback="pending"):
        return topic_entries.get(f"topic/{topic}/{key}", {}).get("status", fallback)

    analysis_status = status("analysis")
    scope_status = status("scope", analysis_status if not model.get("scope") else "pending")
    def annotate(items, kind, key):
        return [{**r, "approval_status": state} for r in items
                if (state := status(f"{kind}/{key(r)}", analysis_status)) == "approved" or include_pending]

    concepts = annotate(model["concepts"], "concept", lambda c: c["id"])
    relations = annotate(model["relations"], "relation", lambda e: "/".join(relation_key(e)))
    groups = annotate(model.get("report_groups", []), "category", lambda g: g["id"])
    if include_pending or (scope_status == analysis_status == "approved"
                           and len(concepts) == len(model["concepts"]) and len(relations) == len(model["relations"])
                           and len(groups) == len(model.get("report_groups", []))
                           and all(s["source_id"] in approved_sources for s in bundle["sources"])):
        # Display state is separate from semantic data: adding it to the pinned model would
        # invalidate editorial signatures and document-stage hashes on an unchanged edition.
        return {**bundle, "scope_approval": scope_status, "analysis_approval": analysis_status,
                "report_approval": {key: row["status"] for key, row in topic_entries.items()
                                    if key.startswith(f"topic/{topic}/")}}

    if not concepts and scope_status != "approved" and analysis_status != "approved" and not groups:
        return None
    ids = {c["id"] for c in concepts}
    # Resolve against the complete original graph before reducing it. Removing a competing
    # mapping must never turn an originally ambiguous assertion into approved evidence.
    _, supported = canonical_relation_evidence(bundle)
    edges = [e for e in relations if e["from_id"] in ids and e["to_id"] in ids
             and relation_key(e) in supported and all(r["source_id"] in approved_sources for r in e["evidence"])]
    keys = {relation_key(e) for e in edges}
    groups = [{**g, "concepts": [k for k in g["concepts"] if k in ids]} for g in groups]
    review = model.get("schema_review")
    if review:
        review = {**review, "concepts": [c for c in review["concepts"] if c["id"] in ids],
                  "relations": [r for r in review["relations"] if relation_key(r) in keys]}
    source_rows = [s for s in bundle["sources"] if s["source_id"] in approved_sources]
    mapped = [m for m in model["mappings"] if m["canonical_id"] in ids and m["source_id"] in approved_sources]
    projection = dict(model, concepts=concepts, relations=edges, mappings=mapped, schema_review=review,
                      report_groups=groups, map_focus=[k for k in model.get("map_focus", []) if k in ids],
                      specimen_cases=[], predicate_registry=None, subjects=[],
                      questions=model.get("questions", []) if scope_status == analysis_status == "approved" else [],
                      scope=model.get("scope", "") if scope_status == "approved" else "",
                      title=model["title"] if scope_status == "approved" else "Ontology")
    return dict(bundle, model=projection, sources=source_rows, subjects=[], scope_approval=scope_status,
                analysis_approval=analysis_status, partial_approval=True,
                patterns=[p for p in bundle["patterns"] if p["id"] in ids])


def project_edition(snapshot, approval_filter):
    """Return a scoped snapshot and publication status; never mutate the data under review."""
    if approval_filter not in {"approved", "all"}:
        raise ValueError("Choose approved or all as the PDF approval filter.")
    domain = snapshot["domain"]
    domain_id = domain["id"]
    if any(r.get("domain_id") != domain_id for r in snapshot["items"]):
        raise ValueError("The report contains a record outside the selected domain.")
    review = snapshot.get("content_review")
    if review is None:
        from .domain_approval import content_review

        review = content_review(snapshot)
    if (review["domain_id"], review["revision"]) != (domain_id, domain["revision"]):
        raise ValueError("The approval review belongs to another domain or revision.")
    entries = review["entries"]
    if approval_filter == "approved" and snapshot.get("approval_delta"):
        from .domain_approval import approved_content_base

        snapshot, restored = approved_content_base(snapshot)
        domain = snapshot["domain"]
        entries = {**entries, **{key: {"status": "approved"} for key in restored}}
    items = snapshot["items"]
    include_pending = approval_filter == "all"
    def status(key):
        return entries.get(key, {}).get("status", "pending")
    visible = [{**item, "approval_status": state} for item in items
               if (state := status(_record_key(item))) == "approved" or include_pending]
    ids = {(i["kind"], i["id"]) for i in visible}
    approved_sources = {key for kind, key in ids if kind == "source"}

    if not include_pending:
        def references(row):
            return {r for r in (row.get("reference"), (row.get("document") or {}).get("url")) if r}
        allowed_urls = {url for row in visible if row["kind"] == "source" for url in references(row)}
        pending_urls = {url for row in items if row["kind"] == "source" and row["id"] not in approved_sources
                        for url in references(row)} - allowed_urls
        for item in visible:
            evidence = item.get("evidence") or {}
            if evidence.get("source_id") and evidence["source_id"] not in approved_sources:
                item["evidence"] = {}
                item["reference"] = ""
            if item.get("reference") in pending_urls:
                item["reference"] = ""
            if item.get("operator_id") and ("operator", item["operator_id"]) not in ids:
                item["operator_id"] = ""
    glossary = {}
    for key, entry in snapshot.get("glossary_evidence", {}).items():
        if ("glossary", key) not in ids:
            continue
        if include_pending:
            glossary[key] = entry
            continue
        citation = entry.get("definition_citation")
        glossary[key] = dict(entry, supporting_passages=[c for c in entry["supporting_passages"] if c["source_id"] in approved_sources],
                             review_issues=[r for r in entry["review_issues"] if not r.get("source_id") or r["source_id"] in approved_sources])
        if citation and citation["source_id"] not in approved_sources:
            glossary[key].update(definition_citation=None, definition_status="uncited")
    models, vocabularies = {}, {}
    for key, bundle in snapshot.get("ontology_models", {}).items():
        if (bundle["domain_id"], bundle["topic_id"]) != (domain_id, key):
            raise ValueError("The ontology belongs to a different domain or topic.")
        published = _scoped_topic(bundle, entries, approved_sources, include_pending=include_pending)
        if published is None:
            continue
        models[key] = published
        if published.get("partial_approval"):
            vocabularies[key] = {"domain_id": domain_id, "topic_id": key,
                                 "analysis_revision": bundle.get("analysis_revision"), "groups": []}
        elif key in snapshot.get("source_vocabularies", {}):
            vocabularies[key] = snapshot["source_vocabularies"][key]
    description_status = status("domain/description")
    domain = {**domain, "description_approval": description_status}
    if description_status != "approved" and not include_pending:
        domain["description"] = ""
        if "domain/description" in entries:
            domain["title"] = domain_id
    return dict(snapshot, domain=domain, items=visible, glossary_evidence=glossary, ontology_models=models,
                source_vocabularies=vocabularies,
                catalog_class_witnesses={k: w for k, w in snapshot.get("catalog_class_witnesses", {}).items()
                                         if ("ontology", k) in ids and (include_pending or w.get("source_id") in approved_sources)}), review
