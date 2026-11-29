"""Small, navigable MCP views of a revision-pinned source ontology analysis."""

from fractions import Fraction
from typing import Annotated, Any, Literal

from pydantic import Field

from . import domain_ontology as core
from .domain_ontology import AlignmentPart, DomainModel, SourceGraph
from .domain_predicate_notes import relation_meaning
from .domain_rdf_graph import connected_groups, connected_projection, connectivity_audit, project_graph, witness_counts
from .domain_schema_review import relation_key, source_relation_witnesses
from .domain_semantics import pin_document_quote
from .domains import _revision

View = Literal[
    "summary",
    "sources",
    "source",
    "staged_source",
    "patterns",
    "pattern",
    "relations",
    "graph",
    "catalogued_graph",
    "connectivity",
    "schema_validation",
    "specimen_validation",
    "relation_evidence",
    "relation_meaning",
    "subjects",
    "subject",
    "changes",
    "alignment_part",
]
Part = Literal["concepts", "relations", "components", "observations", "mappings", "subjects", "omitted", "examples", "counterexamples", "assertion_readings"]
Offset = Annotated[int, Field(ge=0)]
Limit = Annotated[int, Field(ge=1, le=40)]


def _page(rows, offset, limit):
    end = min(len(rows), offset + limit)
    return {
        "rows": rows[offset:end],
        "total": len(rows),
        "offset": offset,
        "next_offset": end if end < len(rows) else None,
    }


def _component_rows(graph, scope, layer, **source):
    owner = {key: scope[key] for key in ("domain_id", "domain_revision", "topic_id", "analysis_revision")}
    return [{**group, **owner, "layer": layer, **source} for group in connected_groups(graph)]


def _source_omissions(local, edges):
    """Keep the source term and its citation when it has no witnessed non-reflexive edge."""
    graph = connected_projection({"nodes": list(local.values()), "edges": edges})
    recorded = {endpoint for edge in edges for endpoint in (edge["from_id"], edge["to_id"])}
    self_references = {e["from_id"] for e in edges if e["from_id"] == e["to_id"] and e["evidence_count"] > 0}
    rows = []
    for omitted in graph["omitted_nodes"]:
        key = omitted["id"]
        reason = omitted["reason"]
        if key in self_references:
            reason = "only_self_reference"
        elif key not in recorded:
            reason = "no_recorded_relation"
        rows.append({**local[key], "reason": reason})
    return rows


def _ordered_sources(rows, order):
    """Rank measured source-local citation shares across the whole selected topic, before paging."""
    measured = []
    for row in rows:
        captured, cited = row.get("passage_count"), row.get("cited_passage_count")
        if (row.get("status") in {"analyzed", "no_evidence"} and row.get("sha256")
                and type(captured) is int and type(cited) is int and 0 <= cited <= captured and captured > 0):
            measured.append(row)
    scope = {"order": order or "inventory", "assigned": len(rows), "measured": len(measured),
             "unranked": len(rows) - len(measured)}
    if order == "lowest_citation_share":
        measured.sort(key=lambda r: (Fraction(r["cited_passage_count"], r["passage_count"]),
                                     -r["passage_count"], r["source_id"]))
        return measured, scope
    return rows, scope


def _summary(result):
    fields = (
        "domain_id",
        "domain_revision",
        "topic_id",
        "analysis_revision",
        "base_revision",
        "latest_analysis_revision",
        "review_state",
        "proposal_id",
        "draft_changed",
        "title",
        "scope",
        "questions",
        "coverage",
        "stale",
        "stats",
        "specimen_validation",
        "schema_validation",
    )
    summary = {k: result[k] for k in fields if k in result}
    if publication := result.get("schema_publication"):
        summary["schema_publication"] = {
            "policy": publication["policy"], "status": publication["status"],
            "published_concepts": publication["published_concepts"],
            "published_relations": publication["published_relations"],
            "omitted_concepts": len(publication["withheld_concepts"]),
        }
    summary["changed_source_count"] = len(result.get("changed_sources", []))
    return summary


def _relation_rows(bundle, view, endpoints):
    canonical = bundle.get("model", {})
    entries = canonical.get("relations", [])
    if view == "relations":
        labels = {c["id"]: c["label"] for c in canonical.get("concepts", [])}
        return [
            {
                **{k: v for k, v in edge.items() if k != "evidence"},
                "from_label": labels[edge["from_id"]],
                "to_label": labels[edge["to_id"]],
                "evidence_count": len(edge["evidence"]),
            }
            for edge in entries
        ]
    relation = next(
        (edge for edge in entries if (edge["from_id"], edge["predicate"], edge["to_id"]) == endpoints), None
    )
    if relation is None:
        raise ValueError("Choose a canonical relationship from this domain and topic.")
    return relation["evidence"]


def _cited_edges(bundle, page):
    sources = {s["source_id"]: s for s in bundle["sources"]}
    hits = []
    for edge in page:
        source = sources[edge["source_id"]]
        labels = {c["id"]: c["label"] for c in source["concepts"]}
        local = next(
            r
            for r in source["relations"]
            if all(r[key] == edge[key] for key in ("from_id", "predicate", "to_id"))
        )
        hits.append(
            {
                **edge,
                "from_label": labels[local["from_id"]],
                "to_label": labels[local["to_id"]],
                "quote": local["quote"],
                "locator": local["locator"],
                "sha256": source["sha256"],
                "source_url": source["url"],
                "source_title": source["title"],
            }
        )
    return hits


def ontology_tools(store):
    def pin_witness_page(rows, scope, *, nested=False):
        domain_id = scope["domain_id"]
        with store._transaction() as conn:
            _revision(store._summary(conn, domain_id), scope["domain_revision"])
            cache = {}
            for row in rows:
                witness = row["witness"] if nested else row
                witness.pop("read_domain_document", None)
                if witness.get("topic_id", scope["topic_id"]) != scope["topic_id"]:
                    witness["passage_status"] = "foreign_topic"
                    continue
                if not witness.get("locator") or not isinstance(witness.get("quote"), str):
                    witness["passage_status"] = "incomplete_citation"
                    continue
                status, pin = pin_document_quote(conn, domain_id, {"domain_id": domain_id, **witness},
                                                 cache, require_unique=True)
                witness["passage_status"] = status
                if pin:
                    witness["read_domain_document"] = {
                        **pin["read_domain_document"], "expected_revision": scope["domain_revision"],
                    }

    def list_ontology_topics(domain_id: str, offset: Offset = 0, limit: Limit = 20) -> dict[str, Any]:
        """List applied or drafted topics owned by this domain. A new topic ID can be used with ontology_source_manifest."""
        result = core.list_ontology_topics(store, domain_id)
        return {**_summary(result), **_page(result["topics"], offset, limit)}

    def ontology_source_manifest(
        domain_id: str,
        topic_id: str,
        offset: Offset = 0,
        limit: Limit = 20,
        part: Literal["sources", "alignment_parts"] = "sources",
    ) -> dict[str, Any]:
        """Page the complete assigned source roster for this topic, with current SHA, disposition and draft identity.

        Follow next_offset to exhaustion, including pending or unavailable sources. Read each document with
        read_domain_document using the pinned sha256; stage one local graph or a reasoned disposition per source.
        """
        result = core.ontology_manifest(store, domain_id, topic_id)
        return {**_summary(result), **_page(result.get(part, []), offset, limit)}

    def stage_source_ontology(
        domain_id: str,
        topic_id: str,
        expected_revision: int,
        source: SourceGraph,
        expected_stage_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate source-local concepts, relationships and scoped observations against verbatim passages.

        Supply the current domain revision, exact source version, and expected_stage_id when revising an existing
        draft. Record a reason for each source disposition. Explicit negative evidence is required for absence.
        Staging prepares the topic synthesis for review.
        """
        return core.stage_source_ontology(
            store,
            domain_id,
            topic_id,
            expected_revision,
            source.model_dump(),
            expected_stage_id=expected_stage_id,
        )

    def stage_ontology_alignment(
        domain_id: str,
        topic_id: str,
        expected_revision: int,
        part_id: str,
        part: AlignmentPart | None,
        expected_part_digest: str | None = None,
    ) -> dict[str, Any]:
        """Stage one bounded part of the canonical model, with exactly one header across the topic's parts.

        For large corpora, send canonical concepts and relations in batches and mappings by source. Use
        ontology_source_manifest(part="alignment_parts") to obtain current part IDs and replacement digests.
        Include independent specimen_cases in the header to check expected, scoped subject observations.
        Classify all canonical nodes and directed relations in the header's schema_review.
        Remove a staged part by passing null and its exact digest.
        """
        return core.stage_ontology_alignment(
            store,
            domain_id,
            topic_id,
            expected_revision,
            part_id,
            part.model_dump(exclude_unset=True) if part else None,
            expected_part_digest,
        )

    def preview_domain_ontology(
        domain_id: str, topic_id: str, expected_revision: int, model: DomainModel | None = None
    ) -> dict[str, Any]:
        """Review the proposed shared domain model against the source-local graphs and the scoped corpus.

        Provide qualified alignment rationales (including distinct and related meanings), canonical concepts,
        and relations traceable to source edges. Omit model to assemble the staged alignment parts.
        Inspect coverage and proposal_id before applying.
        Classify every concept and relation in schema_review. Use schema for reusable concepts and
        assertions, specimen for a concrete named entity, and observation for a scoped fact.
        Preserve the topic's known aliases by omitting aliases when revising an existing review.
        Review schema_validation on the proposal before applying. Changes to meaning or evidence need
        an explicit review.
        The specimen_validation summary reports how the proposed model performs against authored cases.
        Omit specimen_cases to retain the applied suite. An explicit empty list clears it.
        """
        return core.preview_domain_ontology(
            store,
            domain_id,
            topic_id,
            expected_revision,
            model.model_dump(exclude_unset=True) if model else None,
        )

    def apply_domain_ontology(
        domain_id: str, topic_id: str, expected_revision: int, proposal_id: str,
        semantic_proposal_id: str | None = None,
    ) -> dict[str, Any]:
        """Commit a reviewed topic to its original domain and revision.

        To correct both a topic and an editorial record, preview_domain_ontology and preview_semantic_changes
        must use the same domain revision. Inspect both previews. Supply both proposal IDs in this call to
        commit together. A stale stage or invalid proposal rolls back the whole correction. Retry using the
        original pair and expected_revision. Follow analysis_revision for the graph and domain_revision
        for catalog records and exports.
        """
        return core.apply_domain_ontology(store, domain_id, topic_id, expected_revision, proposal_id, semantic_proposal_id)

    def read_domain_ontology(
        domain_id: str,
        topic_id: str,
        view: View = "summary",
        source_id: str | None = None,
        concept_id: str | None = None,
        part: Part | None = None,
        subject_id: str | None = None,
        category: Literal["shared", "single-source", "unresolved"] | None = None,
        state: Literal["present", "conditional", "absent", "unknown", "conflict"] | None = None,
        match: Literal["exact", "equivalent", "broader", "narrower", "related", "distinct"] | None = None,
        from_id: str | None = None,
        predicate: str | None = None,
        to_id: str | None = None,
        part_id: str | None = None,
        revision: int | None = None,
        proposal_id: str | None = None,
        offset: Offset = 0,
        limit: Limit = 20,
        source_order: Literal["inventory", "lowest_citation_share"] | None = None,
        local_id: str | None = None,
    ) -> dict[str, Any]:
        """Navigate one topic analysis. Read summary, sources, patterns, subjects, canonical relations or changes.

        Pin revision to analysis_revision when following pages of an applied model. In sources, request source_order="lowest_citation_share"
        for a topic-wide ranking of captured sources with analyzed or no_evidence dispositions.
        Equal cited/captured fractions sort by larger document, then source ID. source_coverage gives the
        measured and unranked counts. Omit source_order for the full inventory in its original order.
        For source or staged_source,
        supply source_id and part concepts, relations, mappings, observations or omitted. The source's concepts
        are its full inventory. Part omitted returns source-local terms without a cited connection to a different
        term in that source, their reasons, and each term's own citation. For pattern supply concept_id
        and part subjects, mappings or observations; filter observations by subject_id to inspect its evidence.
        For an applied source, pass part="observations" and optionally combine local_id, subject_id and
        state (present, conditional or absent). The total counts matching observations before pagination,
        while counts.observations covers the whole source. Zero matches means no recorded row meets
        those conditions. Use view="pattern", part="subjects", concept_id and subject_id for a canonical
        comparison cell, including unknown or conflict. Examine its observations to compare scopes.
        Source concepts and relations carry the selected source record and digest. Their exact passage links,
        when available, are pinned to that captured version and the current domain revision.
        For relation_evidence or relation_meaning pass the directed canonical from_id, predicate and to_id.
        A uniquely verified quotation includes read_domain_document arguments for its exact Unicode span.
        relation_meaning returns the topic's editorial reading and the selected assertion's own evidence.
        Use part examples, counterexamples or assertion_readings to page its pinned editorial cases.
        Page graph for the reviewed schema, catalogued_graph for the aligned vocabulary including
        specimen terms and scoped assertions, and schema_validation for classification issues.
        Both diagrams require a cited connection to another concept. Page part omitted to review
        withheld terms at the same revision. Original terms remain in the underlying alignment.
        Read part components on graph, catalogued_graph or an applied source for the connected groups,
        their member IDs and a real directed relationship from each group. An anchor identifies a group
        only within the chosen layer, source and revision.
        Use connectivity to inspect degree-zero schema concepts, their pinned source IDs, scoped canonical
        links, local directed assertions and observations on mapped terms, including narrower matches.
        A local assertion still needs semantic review. For the RDF concept graph, page part concepts and then relations at the same
        analysis revision. Each node has its canonical IRI. Each directed edge has its original predicate.
        Read a draft alignment_part by part_id and select part concepts, mappings or relations. To inspect
        a proposal before committing, pass proposal_id in place of revision. For subject, pass subject_id and
        filter canonical patterns by state. Filter patterns by category and mapping rows by match.
        Unknown indicates no qualifying observation. Explicit absence and conflicting evidence have distinct states.
        Use specimen_validation for replayed, evidence-backed expected versus actual results. Limit results
        to one specimen with subject_id. The summary covers the complete suite at this analysis revision.
        """
        if source_order is not None and (view != "sources" or source_order not in {"inventory", "lowest_citation_share"}):
            raise ValueError("Choose a source_order only for the sources view.")
        if local_id is not None and (view != "source" or part != "observations" or not source_id):
            raise ValueError("A local_id requires an applied source and part observations.")
        if part == "components" and view not in {"graph", "catalogued_graph", "source"}:
            raise ValueError("Read connected groups in an applied topic graph or source.")
        source_view = view in {"source", "staged_source"}
        pattern_cells = view == "pattern" and part in {None, "subjects", "observations"}
        if subject_id is not None and not (source_view or pattern_cells or view in {"subject", "specimen_validation"}):
            raise ValueError("Choose a specimen view that can apply subject_id.")
        if state is not None and not (source_view or pattern_cells or view == "subject"):
            raise ValueError("Choose observations or a comparison view that can apply state.")
        core_view = {
            "subjects": "summary",
            "changes": "summary",
            "relations": "model",
            "graph": "model",
            "catalogued_graph": "model",
            "connectivity": "model",
            "relation_evidence": "model",
            "relation_meaning": "model",
        }.get(view, view)
        arguments = dict(
            view=core_view,
            source_id=source_id,
            concept_id=concept_id,
            revision=revision,
            part_id=part_id,
            proposal_id=proposal_id,
        )
        if core_view == "subject":
            arguments["subject_id"] = subject_id
        result = core.read_domain_ontology(store, domain_id, topic_id, **arguments)
        out = _summary(result)
        if view == "summary":
            return out
        if view == "alignment_part":
            selected = part or "concepts"
            if selected not in {"concepts", "mappings", "relations"}:
                raise ValueError("Choose concepts, mappings or relations for an alignment part.")
            block = result["part"]
            out.update(part_id=part_id, header=block.get("header"), digest=result.get("digest"))
            rows = block.get(selected, [])
        elif view in {"source", "staged_source"}:
            selected = part or "concepts"
            if selected not in {"concepts", "relations", "mappings", "observations", "components", "omitted"}:
                raise ValueError("Choose concepts, relations, mappings, observations, components or omitted for a source.")
            if subject_id is not None or state is not None:
                if view != "source" or selected != "observations" or out.get("analysis_revision") is None:
                    raise ValueError("Source specimen and state filters require an applied source with part observations.")
                if state in {"unknown", "conflict"}:
                    raise ValueError("Unknown and conflict are comparison states. Use view pattern, part subjects, and the canonical concept.")
                if subject_id is not None and subject_id not in {s["id"] for s in result["subjects"]}:
                    raise ValueError("Choose a specimen belonging to this domain and topic.")
            item = result["source"]
            collections = {"concepts", "relations", "mappings", "observations"}
            out["source"] = {k: v for k, v in item.items() if k not in collections}
            out["counts"] = {k: len(item.get(k, [])) for k in collections}
            out["component_directory"] = view == "source"
            out["source_omissions_available"] = True
            rows = item.get(selected, [])
            local = {c["id"]: c for c in item.get("concepts", [])}
            if view == "source" and selected == "observations" and out.get("analysis_revision") is not None:
                out["observation_filter_fields"] = ["local_id", "subject_id", "state"]
            if local_id is not None:
                if local_id not in local:
                    raise ValueError("Choose a concept in the selected source ontology.")
                out["local_term"] = {k: local[local_id][k] for k in ("id", "label")}
            filters = {
                key: value
                for key, value in (("local_id", local_id), ("subject_id", subject_id), ("state", state))
                if value is not None
            }
            if filters:
                rows = [row for row in rows if all(row[key] == value for key, value in filters.items())]
            if subject_id is not None or state is not None:
                out["observation_filters"] = filters
            if selected in {"relations", "components", "omitted"}:
                witnesses = source_relation_witnesses({
                    "domain_id": domain_id, "topic_id": topic_id, "sources": [item],
                })
                rows = [
                    {**r, "from_label": local[r["from_id"]]["label"], "to_label": local[r["to_id"]]["label"],
                     "evidence_count": int((source_id, *relation_key(r)) in witnesses)}
                    for r in item.get("relations", [])
                ]
                if selected == "components":
                    rows = _component_rows({"nodes": list(local.values()), "edges": rows}, out, "source",
                                           source_id=item["source_id"], sha256=item.get("sha256"))
                if selected == "omitted":
                    rows = _source_omissions(local, rows)
                if selected in {"components", "omitted"}:
                    out["part"] = selected
                    out["counts"][selected] = len(rows)
            elif selected == "mappings":
                rows = [
                    {
                        **r,
                        **{k: local[r["local_id"]][k] for k in ("quote", "locator")},
                        "local_label": local[r["local_id"]]["label"],
                    }
                    for r in rows
                ]
        elif view == "pattern":
            out["pattern"] = result["pattern"]
            selected = part or "subjects"
            cells = result.get("cells", [])
            if selected == "observations" and state in {"unknown", "conflict"}:
                raise ValueError("Unknown and conflict are comparison states. Use part subjects to read them.")
            if subject_id is not None:
                if subject_id not in {s["id"] for s in result["subjects"]}:
                    raise ValueError("Choose a specimen belonging to this domain and topic.")
                cells = [cell for cell in cells if cell["subject_id"] == subject_id]
            if selected == "subjects":
                rows = [
                    {
                        **{k: v for k, v in cell.items() if k != "observations"},
                        "observation_count": len(cell.get("observations", [])),
                    }
                    for cell in cells
                ]
            elif selected == "observations":
                rows = [observation for cell in cells for observation in cell.get("observations", [])]
            elif selected == "mappings":
                rows = result.get("mappings", [])
            else:
                raise ValueError("Choose subjects, observations or mappings for a pattern.")
        elif view == "specimen_validation":
            rows = result["specimen_results"]
            if subject_id is not None:
                if subject_id not in {s["id"] for s in result["subjects"]}:
                    raise ValueError("Choose a specimen belonging to this domain and topic.")
                rows = [row for row in rows if row["subject_id"] == subject_id]
        elif view == "schema_validation":
            rows = result["schema_issues"]
        elif view == "connectivity":
            audit = connectivity_audit(result["model"])
            rows = audit.pop("rows")
            out["connectivity"] = audit
        elif view in {"graph", "catalogued_graph"}:
            selected = part or "concepts"
            if selected not in {"concepts", "relations", "omitted", "components"}:
                raise ValueError("Choose concepts, relations, components or omitted for the RDF graph.")
            graph = project_graph(
                result["model"],
                include_evidence=False,
                layer="catalogued" if view == "catalogued_graph" else "schema",
            )
            nodes, edges = graph["nodes"], graph["edges"]
            if selected == "components":
                layer = "catalogued" if view == "catalogued_graph" else "schema"
                rows = _component_rows(graph, out, layer)
            else:
                rows = {"concepts": nodes, "relations": edges, "omitted": graph["omitted_nodes"]}[selected]
            page = _page(rows, offset, limit)
            return {
                **out,
                **page,
                "part": selected,
                "component_directory": True,
                "counts": {
                    "concepts": len(nodes), "relations": len(edges),
                    **({"components": len(rows)} if selected == "components" else {}),
                    "total_concepts": graph["total_concepts"], "omitted_concepts": len(graph["omitted_nodes"]),
                },
            }
        elif view in {"relations", "relation_evidence", "relation_meaning"}:
            rows = _relation_rows(result.get("model", {}), view, (from_id, predicate, to_id))
            if view != "relations":
                out["relation"] = {"from_id": from_id, "predicate": predicate, "to_id": to_id}
            if view == "relation_meaning":
                header, cases = relation_meaning(result["model"], (from_id, predicate, to_id))
                out["predicate_meaning"] = header
                if part is not None:
                    if part not in cases:
                        raise ValueError("Choose examples, counterexamples or assertion_readings for this view.")
                    page = _page(cases[part], offset, limit)
                    bundle = result["model"]
                    labels = {term["id"]: term["label"] for term in bundle["model"]["concepts"]}
                    sources = {s["source_id"]: s for s in bundle["sources"]}
                    page["rows"] = [
                        {**case, "from_label": labels[case["from_id"]], "to_label": labels[case["to_id"]],
                         "witness": {**case["witness"], "source_title": sources[case["witness"]["source_id"]]["title"]}}
                        for case in page["rows"]
                    ]
                    pin_witness_page(page["rows"], out, nested=True)
                    return {**out, "part": part, **page}
        elif view == "subject":
            out["subject"] = result["subject"]
            rows = result["patterns"]
        else:
            rows = result.get("changed_sources" if view == "changes" else view, [])
        if view == "sources":
            rows, out["source_coverage"] = _ordered_sources(rows, source_order)
        if state and (
            view == "subject" or (view == "pattern" and part in {None, "subjects", "observations"})
        ):
            rows = [row for row in rows if row.get("state") == state]
        if category and view in {"patterns", "subject"}:
            rows = [row for row in rows if row["category"] == category]
        if match and part == "mappings":
            rows = [row for row in rows if row["match"] == match]
        if view in {"relation_evidence","relation_meaning"}:
            rows = _cited_edges(result["model"], rows)
            out["witness_counts"] = witness_counts(rows)
        page = _page(rows, offset, limit)
        if view == "source" and selected in {"concepts", "relations", "observations", "omitted"} and page["rows"]:
            owner = {k: out[k] for k in ("domain_id", "topic_id", "analysis_revision")}
            owner.update(source_id=item["source_id"], sha256=item.get("sha256"))
            if item["source_id"] != source_id or any(
                row.get(k, v) != v for row in page["rows"] for k, v in owner.items()
            ):
                raise ValueError("A source citation belongs to another source, version, topic or domain.")
            page["rows"] = [{**row, **owner} for row in page["rows"]]
            pin_witness_page(page["rows"], out)
        if view in {"relation_evidence", "relation_meaning"}:
            pin_witness_page(page["rows"], out)
        return {**out, **page}

    return (
        list_ontology_topics,
        ontology_source_manifest,
        stage_source_ontology,
        stage_ontology_alignment,
        preview_domain_ontology,
        apply_domain_ontology,
        read_domain_ontology,
    )
