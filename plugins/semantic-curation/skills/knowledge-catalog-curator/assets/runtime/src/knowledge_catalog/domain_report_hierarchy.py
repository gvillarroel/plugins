"""Project one catalog snapshot into topic-scoped hierarchies, relations and cited observations."""

from __future__ import annotations

from collections import defaultdict

from .domain_ontology import IDENTITY, _evidence_state
from .domain_schema_review import schema_model


def _by_label(item):
    return item["label"].casefold(), item["id"]


def _catalog_tree(items, relation):
    nodes = {
        item["id"]: {
            "id": item["id"],
            "label": item["title"],
            "definition": item.get("description", ""),
            "children": [],
        }
        for item in items
    }
    roots = []
    for item in sorted(items, key=lambda r: _by_label(nodes[r["id"]])):
        evidence = item.get("evidence") or {}
        parent = nodes.get(evidence.get("target_id")) if evidence.get("relation") == relation else None
        children = parent["children"] if parent else roots
        children.append(nodes[item["id"]])
    # The catalog domain rejects cyclic edits, but imported malformed input must not silently vanish.
    stack = roots.copy()
    visited = 0
    while stack:
        node = stack.pop()
        visited += 1
        stack.extend(node["children"])
    if visited != len(nodes):
        raise ValueError("A catalog hierarchy contains a cycle.")
    return roots


def _default_groups(nodes, edges):
    """Use the model's directed is-a statements; an arbitrary relationship cannot imply a category."""
    parents = defaultdict(set)
    children = defaultdict(set)
    for edge in edges:
        if edge["predicate"] in {"is-a", "is_a"}:
            parent, child = edge["to_id"], edge["from_id"]
            parents[child].add(parent)
            children[parent].add(child)
    ancestors = defaultdict(set)
    roots = sorted(children.keys() - parents.keys(), key=lambda key: _by_label(nodes[key]))
    for root in roots:
        stack = [root]
        while stack:
            key = stack.pop()
            if root not in ancestors[key]:
                ancestors[key].add(root)
                stack.extend(children.get(key, ()))
    groups = []
    assigned = set()
    for root in roots:
        members = [k for k in nodes if k != root and ancestors[k] == {root}]
        ordered = [root, *sorted(members, key=lambda k: _by_label(nodes[k]))]
        assigned.update(ordered)
        groups.append(
            dict(id=root, label=nodes[root]["label"], definition=nodes[root]["definition"], concepts=ordered)
        )
    shared = sorted((k for k in nodes if len(ancestors.get(k, ())) > 1), key=lambda k: _by_label(nodes[k]))
    if shared:
        groups.append(
            dict(
                id="_shared",
                label="Cross-classified concepts",
                definition="Concepts with documented paths to multiple root classes.",
                concepts=shared,
            )
        )
        assigned.update(shared)
    return groups, assigned


def _report_groups(model, nodes):
    explicit = model.get("report_groups") or []
    if explicit:
        groups = list(explicit)
        assigned = {key for group in groups for key in group["concepts"]}
    else:
        groups, assigned = _default_groups(nodes, model["relations"])
    rest = sorted(nodes.keys() - assigned, key=lambda key: _by_label(nodes[key]))
    if rest:
        label = "Additional concepts" if groups else "Concepts"
        description = (
            "Canonical concepts outside the preceding branches."
            if groups
            else "The canonical vocabulary aligned from the sources in this topic."
        )
        groups.append(dict(id="_others", label=label, definition=description, concepts=rest))
    return groups


def _project_topic(bundle, index):
    model = bundle["model"]
    anchor = f"topic-{index}"
    nodes = {
        c["id"]: dict(c, anchor=f"{anchor}-concept-{n}", source_ids=set(), subjects={}, observations=[])
        for n, c in enumerate(model["concepts"])
    }
    assignments = {}
    for mapping in model["mappings"]:
        nodes[mapping["canonical_id"]]["source_ids"].add(mapping["source_id"])
        if mapping["match"] in IDENTITY:
            assignments[mapping["source_id"], mapping["local_id"]] = mapping["canonical_id"]
    local_edges = {}
    for source in bundle["sources"]:
        source_id = source["source_id"]
        provenance = dict(source_id=source_id, sha256=source["sha256"], source_url=source["url"])
        for edge in source["relations"]:
            local_edges[source_id, edge["from_id"], edge["predicate"], edge["to_id"]] = {**edge, **provenance}
        for observation in source["observations"] if not bundle.get("partial_approval") else ():
            key = assignments.get((source_id, observation["local_id"]))
            if key is not None:
                nodes[key]["observations"].append({**observation, **provenance})
    for node in nodes.values():
        evidence = defaultdict(list)
        for observation in node["observations"]:
            evidence[observation["subject_id"]].append(observation)
        node["subjects"] = {subject: _evidence_state(records) for subject, records in evidence.items()}
        node["source_ids"] = sorted(node["source_ids"])

    edges = []
    for edge in model["relations"]:
        evidence = [
            local_edges[key]
            for ref in edge["evidence"]
            if (key := (ref["source_id"], ref["from_id"], ref["predicate"], ref["to_id"])) in local_edges
        ]
        edges.append({**edge, "evidence": evidence, "source_ids": sorted({e["source_id"] for e in evidence})})

    schema = schema_model(bundle)
    schema_nodes = {c["id"]: nodes[c["id"]] for c in schema["concepts"]}
    schema_keys = {(e["from_id"], e["predicate"], e["to_id"]) for e in schema["relations"]}
    schema_edges = [e for e in edges if (e["from_id"], e["predicate"], e["to_id"]) in schema_keys]
    subtypes = defaultdict(set)
    if model.get("schema_review"):
        for edge in schema_edges:
            if edge["predicate"] in {"is-a", "is_a"}:
                subtypes[edge["to_id"]].add(edge["from_id"])
    categories = []
    for group_index, group in enumerate(_report_groups(schema, schema_nodes)):
        members = group["concepts"]
        ids = set(members)
        related = [e for e in schema_edges if e["from_id"] in ids or e["to_id"] in ids]
        related.sort(
            key=lambda e: (
                not (e["from_id"] in ids and e["to_id"] in ids),
                -len(e["source_ids"]),
            )
        )
        categories.append(
            {
                "id": group["id"],
                "label": group["label"],
                "definition": group["definition"],
                "anchor": f"{anchor}-category-{group_index}",
                "nodes": [nodes[key] for key in members],
                "relations": related,
            }
        )

    def evidence_rank(node):
        states = set(node["subjects"].values())
        documented_contrast = "absent" in states and bool(states & {"present", "conditional"})
        return documented_contrast, len(node["subjects"]), len(states), "conditional" in states

    observed = [node for node in nodes.values() if node["subjects"]]
    return {
        "id": bundle["topic_id"],
        "label": model["title"],
        "analysis_approval": bundle.get("analysis_approval"),
        "scope": model.get("scope", ""),
        "anchor": anchor,
        "subjects": bundle["subjects"],
        "categories": categories,
        "schema_reviewed": bool(model.get("schema_review")),
        "schema_node_ids": set(schema_nodes),
        "schema_edge_keys": schema_keys,
        "subtype_branches": [
            (schema_nodes[parent], sorted((schema_nodes[key] for key in children), key=_by_label))
            for parent, children in sorted(subtypes.items(), key=lambda row: _by_label(schema_nodes[row[0]]))
        ],
        "instance_records": sorted(
            (node for k, node in nodes.items() if k not in schema_nodes), key=_by_label
        ),
        "nodes": nodes,
        "relations": edges,
        "evidence_example": max(observed, key=evidence_rank, default=None),
    }


def build_report_hierarchy(snapshot, groups=None):
    """Read applied topic models and classified records without merging concepts across topics.

    A node's subjects dictionary contains only directly observed states. A missing key is unknown.
    Scoped observations retain their source version, locator, quotation and applicability qualifier.
    """
    domain_id = snapshot["domain"]["id"]
    for row in snapshot["items"]:
        if row.get("domain_id") != domain_id:
            raise ValueError("The report contains a record outside the selected domain.")
    if groups is None:
        from .domain_report import _report_groups as domain_groups

        groups, _ = domain_groups(snapshot)
    topics = []
    subject_pool = {}
    for index, (topic_id, bundle) in enumerate(sorted(snapshot.get("ontology_models", {}).items())):
        if bundle.get("domain_id") != domain_id or bundle.get("topic_id") != topic_id:
            raise ValueError("The ontology does not belong to this domain and topic.")
        topic = _project_topic(bundle, index)
        topics.append(topic)
        subject_pool.update((s["id"], s) for s in topic["subjects"])
    # Contextual notes remain available with their citations in the detailed taxonomy register.
    taxonomy = [row for row in groups.get("taxonomy", []) if row.get("subtype") != "Evidence note"]
    if any(topic["schema_reviewed"] for topic in topics):
        taxonomy = [
            row
            for row in taxonomy
            if row["id"] not in subject_pool and row.get("subtype") != "Product profile"
        ]
    return {
        "subjects": sorted(subject_pool.values(), key=_by_label),
        "topics": topics,
        "taxonomy": _catalog_tree(taxonomy, "broader"),
        "classes": _catalog_tree(groups.get("ontology", []), "is_a"),
    }
