"""Project the reviewed canonical RDF triples and divide their graph into navigable print panels."""

from collections import Counter, defaultdict, deque
from itertools import chain, combinations, product
from urllib.parse import quote

from .domain_schema_review import (
    canonical_relation_evidence,
    published_schema_model,
    relation_key,
    schema_model,
)


def rdf_iri(domain_id, topic_id, *parts):
    suffix = ":".join(quote(str(part), safe="") for part in parts)
    return f"urn:knowledge-catalog:{domain_id}:{topic_id}:{suffix}"


def witness_counts(witnesses):
    """Keep assignment provenance and distinguish repeated evidence in identical captures."""
    return {
        "evidence_count": len(witnesses),
        "source_count": len({r["source_id"] for r in witnesses}),
        "document_content_count": len({r["sha256"] for r in witnesses}),
        "cited_passage_count": len({(r["sha256"], r["locator"]) for r in witnesses}),
    }


def connected_projection(graph):
    """Build a diagram from evidenced edges joining distinct concepts in this graph."""
    nodes = {row["id"]: row for row in graph["nodes"]}
    edges = []
    degrees = Counter()
    for edge in graph["edges"]:
        head, tail = edge["from_id"], edge["to_id"]
        count = edge.get("evidence_count")
        if head == tail or head not in nodes or tail not in nodes or type(count) is not int or count <= 0:
            continue
        edges.append(edge)
        degrees.update((head, tail))
    omitted = {row["id"]: row for row in graph.get("omitted_nodes", []) if row["id"] not in degrees}
    for key in nodes.keys() - degrees.keys():
        omitted.setdefault(key, {"id": key, "label": nodes[key]["label"], "reason": "no_supported_neighbor"})
    return {
        **graph,
        "nodes": [{**node, "degree": degrees[key]} for key, node in nodes.items() if key in degrees],
        "edges": edges,
        "map_focus": [key for key in graph.get("map_focus", []) if key in degrees],
        "omitted_nodes": sorted(omitted.values(), key=lambda row: (row["label"].casefold(), row["id"])),
        "total_concepts": len(degrees) + len(omitted),
    }


def project_graph(bundle, *, include_evidence=True, layer="schema"):
    """Project the reviewed schema or explicitly inspect the full aligned catalogued graph."""
    domain_id, topic_id = bundle["domain_id"], bundle["topic_id"]
    if layer not in {"schema", "catalogued"}:
        raise ValueError("Choose schema or catalogued as the graph layer.")
    model = schema_model(bundle) if layer == "schema" else bundle["model"]
    review = model.get("schema_review") or {}
    term_roles = {c["id"]: c["role"] for c in review.get("concepts", [])}
    edge_roles = {relation_key(r): r["role"] for r in review.get("relations", [])}
    groups = model.get("report_groups", [])
    memberships = {key: group["id"] for group in groups for key in group["concepts"]}
    nodes = {
        term["id"]: {
            **term,
            **({"role": term_roles[term["id"]]} if term["id"] in term_roles else {}),
            "iri": rdf_iri(domain_id, topic_id, "canonical", term["id"]),
            "group_id": memberships.get(term["id"]),
            "degree": 0,
        }
        for term in model["concepts"]
    }
    _, supported = canonical_relation_evidence(bundle)
    published = published_schema_model(bundle) if layer == "schema" else model
    registry = bundle["model"].get("predicate_registry") or {}
    defined_predicates = {card["predicate"] for card in registry.get("definitions", [])}
    edges = []
    for relation in sorted(published["relations"], key=relation_key):
        origin, predicate, target = relation_key(relation)
        witnesses = supported.get((origin, predicate, target), [])
        # IDs conform to the ontology's colon-free Id schema; reversing an edge changes its identity.
        edge = {
            **(
                {"role": edge_roles[origin, predicate, target]}
                if (origin, predicate, target) in edge_roles
                else {}
            ),
            "id": ":".join((origin, predicate, target)),
            "from_id": origin,
            "predicate": predicate,
            "to_id": target,
            "iri": rdf_iri(domain_id, topic_id, "canonical-edge", origin, predicate, target),
            "predicate_iri": rdf_iri(domain_id, topic_id, "relation", predicate),
            **witness_counts(witnesses),
        }
        if include_evidence:
            edge["evidence"] = witnesses
        if predicate in defined_predicates:
            edge["has_predicate_definition"] = True
        edges.append(edge)
    graph = connected_projection(
        {
            "domain_id": domain_id,
            "topic_id": topic_id,
            "analysis_revision": bundle["analysis_revision"],
            "title": model["title"],
            "map_focus": list(model.get("map_focus", [])),
            "groups": [{"id": group["id"], "label": group["label"]} for group in groups],
            "nodes": [nodes[key] for key in sorted(nodes)],
            "edges": edges,
        }
    )
    if layer == "schema" and graph["omitted_nodes"]:
        graph["omitted_nodes"] = _explain_omissions(bundle, graph["omitted_nodes"])
    return graph


def _explain_omissions(bundle, omitted):
    """Distinguish scoped and source-only evidence from a publishable schema relationship."""
    isolated = {n["id"]: n for n in omitted}
    # A local term can map to several canonical terms, with different strengths.
    mapped = defaultdict(set)
    sources = defaultdict(set)
    reviewed_endpoints = {
        endpoint for e in schema_model(bundle)["relations"] for endpoint in (e["from_id"], e["to_id"])
    }
    for mapping in bundle["model"]["mappings"]:
        concept = mapping["canonical_id"]
        if concept in isolated:
            mapped[mapping["source_id"], mapping["local_id"]].add(concept)
            sources[concept].add(mapping["source_id"])
    canonical, local, observations = Counter(), Counter(), Counter()
    for edge in bundle["model"]["relations"]:
        canonical.update({edge["from_id"], edge["to_id"]} & isolated.keys())
    for source in bundle["sources"]:
        sid = source["source_id"]
        for edge in source["relations"]:
            # Count each source assertion just once for a concept, even for loops and co-mappings.
            local.update(mapped[sid, edge["from_id"]] | mapped[sid, edge["to_id"]])
        for observation in source["observations"]:
            observations.update(mapped[sid, observation["local_id"]])
    rows = []
    for concept, node in sorted(isolated.items(), key=lambda item: (item[1]["label"].casefold(), item[0])):
        if concept in reviewed_endpoints and not bundle["model"].get("schema_review") and local[concept]:
            reason = "schema_review_required"
        elif concept in reviewed_endpoints:
            reason = "no_supported_neighbor"
        elif canonical[concept]:
            reason = "scoped_canonical_relations_only"
        elif local[concept]:
            reason = "source_relations_only"
        else:
            reason = "no_recorded_relation"
        rows.append(
            {
                "id": concept,
                "label": node["label"],
                "reason": reason,
                "scoped_relations": canonical[concept],
                "source_relations": local[concept],
                "source_observations": observations[concept],
                "source_ids": sorted(sources[concept]),
            }
        )
    return rows


def connectivity_audit(bundle):
    """Explain omitted concepts against canonical assertions and the pinned source graphs."""
    graph = project_graph(bundle, include_evidence=False)
    rows = graph["omitted_nodes"]
    return {
        "concepts": graph["total_concepts"],
        "visible_concepts": len(graph["nodes"]),
        "relations": len(graph["edges"]),
        "isolated_concepts": len(rows),
        "by_reason": dict(sorted(Counter(r["reason"] for r in rows).items())),
        "rows": rows,
    }


def _weak_components(neighbors):
    unseen = set(neighbors)
    result = []
    while unseen:
        seed = unseen.pop()
        members, pending = {seed}, [seed]
        while pending:
            new = neighbors[pending.pop()] & unseen
            unseen -= new
            members.update(new)
            pending.extend(new)
        result.append(members)
    return sorted(result, key=lambda group: (-len(group), min(group)))


def connected_groups(graph):
    """Describe weak components using one genuine directed reading in each visible group."""
    projected = connected_projection(graph)
    labels = {n["id"]: n["label"] for n in projected["nodes"]}
    neighbors = defaultdict(set)
    outgoing = defaultdict(list)
    for edge in projected["edges"]:
        a, b = edge["from_id"], edge["to_id"]
        neighbors[a].add(b)
        neighbors[b].add(a)
        outgoing[a].append(edge)

    def example_order(edge):
        a, p, b = relation_key(edge)
        return (-edge.get("document_content_count", 0), -len(neighbors[a] | neighbors[b]),
                labels[a].casefold(), p, labels[b].casefold(), a, b)

    result = []
    for members in _weak_components(neighbors):
        edges = [e for node in members for e in outgoing[node]]
        a, predicate, b = relation_key(min(edges, key=example_order))
        ordered = sorted(members)
        result.append({"anchor_id": ordered[0], "node_ids": ordered, "node_count": len(ordered),
                       "edge_count": len(edges), "representative": {
                           "from_id": a, "predicate": predicate, "to_id": b,
                           "from_label": labels[a], "to_label": labels[b],
                       }})
    return result


class _Atlas:
    def __init__(self, graph, max_nodes, max_edges, opening_node=None):
        self.opening_node = opening_node
        self.max_nodes = max_nodes
        self.max_edges = max_edges
        self.nodes = {node["id"]: node for node in graph["nodes"]}
        self.edges = {edge["id"]: edge for edge in graph["edges"]}
        self.endpoints = {key: {e["from_id"], e["to_id"]} for key, e in self.edges.items()}
        self.incident = defaultdict(set)
        self.neighbors = defaultdict(set)
        for key, ends in self.endpoints.items():
            for node in ends:
                self.incident[node].add(key)
                self.neighbors[node].update(ends - {node})
        self.groups = {g["id"]: i for i, g in enumerate(graph.get("groups", []))}
        self.focus = [key for key in graph.get("map_focus", []) if self.incident.get(key)]
        self.remaining = set(self.edges)
        self.panels = []

    def node_order(self, key):
        return (
            -len(self.neighbors[key]),
            self.groups.get(self.nodes[key].get("group_id"), len(self.groups)),
            self.nodes[key]["label"].casefold(),
            key,
        )

    def edge_order(self, key):
        return -self.edges[key].get("evidence_count", 0), key

    def components(self):
        """Discover the connected components of the displayed graph."""
        return _weak_components(self.neighbors)

    def panel(self, kind, focus=None):
        return {
            "id": f"graph-{len(self.panels) + 1}",
            "kind": kind,
            "title": self.nodes[focus]["label"] if focus is not None else "Ontology graph",
            "focus_id": focus,
            "node_ids": [focus] if focus is not None else [],
            "edge_ids": [],
            "portals": {},
        }

    def add(self, panel, key):
        missing = self.endpoints[key].difference(panel["node_ids"])
        if len(panel["node_ids"]) + len(missing) > self.max_nodes or len(panel["edge_ids"]) >= self.max_edges:
            return False
        panel["node_ids"].extend(sorted(missing))
        panel["edge_ids"].append(key)
        self.remaining.discard(key)
        return True

    def grow(self, panel, stops):
        """Grow through adjacent evidence, with preference for an undisplayed endpoint in the same branch."""
        while len(panel["edge_ids"]) < self.max_edges:
            current = set(panel["node_ids"])
            candidates = set()
            for node in current.difference(stops):
                candidates.update(self.incident[node] & self.remaining)
            # A reviewed gateway is shown once at the edge of the overview; its fan-out belongs to detail.
            candidates = {
                key
                for key in candidates
                if not (self.endpoints[key] & current & stops)
                and len(current | self.endpoints[key]) <= self.max_nodes
            }
            if not candidates:
                return
            focus_group = self.nodes[panel["focus_id"]].get("group_id")

            def priority(key):
                ends = self.endpoints[key]
                same_group = any(self.nodes[n].get("group_id") == focus_group for n in ends - current)
                return not bool(ends - current), not same_group, self.edge_order(key)

            self.add(panel, min(candidates, key=priority))

    def overview(self, component, opening_node=None):
        # Starting inside the component lets the reader arrive at a reviewed gateway through a real edge.
        stops = set(self.focus) & component
        center = opening_node if opening_node in component else min(component - stops or component, key=self.node_order)
        stops.discard(center)
        panel = self.panel("overview", center)
        panel["title"] = "Ontology graph"
        parents = {center: None}
        queue = deque([center])
        while queue:
            node = queue.popleft()
            if node in stops:
                continue
            for other in sorted(self.neighbors[node], key=self.node_order):
                if other not in parents:
                    key = min(self.incident[node] & self.incident[other], key=self.edge_order)
                    parents[other] = node, key
                    queue.append(other)
        paths = []
        for gateway in self.focus:
            if gateway not in stops or gateway not in parents:
                continue
            node, path = gateway, []
            while node != center:
                node, key = parents[node]
                path.append(key)
            paths.append((len(path), self.node_order(gateway), path[::-1]))
        for _, _, path in sorted(paths):
            new = [key for key in path if key not in panel["edge_ids"]]
            additions = set(panel["node_ids"]).union(*(self.endpoints[key] for key in new))
            if len(additions) <= self.max_nodes and len(panel["edge_ids"]) + len(new) <= self.max_edges:
                for key in new:
                    self.add(panel, key)
        self.grow(panel, stops)
        self.panels.append(panel)

    def focus_panels(self):
        # Repeat the entry edge on a gateway's own sheet so that all incoming and outgoing triples are readable.
        first = self.panels[0]["node_ids"]
        for focus in sorted(self.focus, key=lambda key: (key not in first, self.node_order(key))):
            if not self.incident[focus] & self.remaining:
                continue
            pending = sorted(self.incident[focus], key=self.edge_order)
            while pending:
                panel = self.panel("detail", focus)
                deferred = [key for key in pending if not self.add(panel, key)]
                if not deferred:
                    self.grow(panel, set(self.focus) - {focus})
                self.panels.append(panel)
                pending = deferred

    def remaining_panels(self):
        visible = {node for panel in self.panels for node in panel["node_ids"]}
        while self.remaining:
            counts = defaultdict(int)
            for key in self.remaining:
                for node in self.endpoints[key]:
                    counts[node] += 1
            seed = min(counts, key=lambda n: (n not in visible, -counts[n], self.node_order(n)))
            panel = self.panel("detail", seed)
            self.grow(panel, set())
            self.panels.append(panel)
            visible.update(panel["node_ids"])

    def combine_fragments(self):
        """Share a page between small disconnected residual graphs; no connector is added between them."""
        merged = []
        fragments = {}
        for panel in self.panels:
            prev = merged[-1] if merged else None
            if (
                prev
                and prev["kind"] == panel["kind"] == "detail"
                and prev["focus_id"] not in self.focus
                and panel["focus_id"] not in self.focus
                and not set(prev["node_ids"]) & set(panel["node_ids"])
                and len(prev["node_ids"]) + len(panel["node_ids"]) <= self.max_nodes
                and len(prev["edge_ids"]) + len(panel["edge_ids"]) <= self.max_edges
            ):
                parts = fragments.setdefault(prev["id"], [prev["node_ids"].copy()])
                parts.append(panel["node_ids"])
                prev["node_ids"].extend(panel["node_ids"])
                prev["edge_ids"].extend(panel["edge_ids"])
            else:
                merged.append(panel)
        for panel in merged:
            if panel["id"] in fragments:
                ids = self.fragment_title_nodes(fragments[panel["id"]])
                panel["title_node_ids"] = ids
                panel["title"] = " · ".join(self.nodes[node]["label"] for node in ids)
        self.panels = merged

    def fragment_title_nodes(self, fragments):
        """Choose distinct literal labels from two separate fragments for a compact heading."""
        # Each fragment starts with its existing branch focus. Prefer these headings
        # when they fit, then try shorter, complete labels from the same fragments.
        options = []
        for first, second in combinations(fragments, 2):
            for left, right in product(first, second):
                a, b = self.nodes[left]["label"], self.nodes[right]["label"]
                if a.casefold() != b.casefold() and len(a) + len(b) + 3 <= 48:
                    alternatives = (left != first[0]) + (right != second[0])
                    if alternatives == 0:
                        return [left, right]
                    options.append((alternatives, [left, right]))
        if options:
            return min(options, key=lambda row: row[0])[1]
        return [min(chain.from_iterable(fragments), key=lambda node: len(self.nodes[node]["label"]))]

    def build(self):
        if not self.nodes:
            return []
        if len(self.nodes) <= self.max_nodes and len(self.edges) <= self.max_edges:
            panel = self.panel("overview")
            panel.update(title="Ontology graph", node_ids=sorted(self.nodes), edge_ids=sorted(self.edges))
            self.panels.append(panel)
        else:
            components = self.components()
            if components:
                opening = next((part for part in components if self.opening_node in part), components[0])
                self.overview(opening, self.opening_node)
                self.focus_panels()
                self.remaining_panels()
                self.combine_fragments()
        occurrences = defaultdict(list)
        for i, panel in enumerate(self.panels, start=1):
            panel["id"] = f"graph-{i}"
            panel["previous_id"] = f"graph-{i - 1}" if i > 1 else None
            panel["next_id"] = f"graph-{i + 1}" if i < len(self.panels) else None
            for node in panel["node_ids"]:
                occurrences[node].append(panel)
        for node, panels in occurrences.items():
            if len(panels) > 1:
                for i, panel in enumerate(panels):
                    # The overview links straight to the node's branch; detail sheets can be followed in order.
                    target = panels[(i + 1) % len(panels)]
                    if panel["kind"] == "overview":
                        target = next((p for p in panels[1:] if p["focus_id"] == node), target)
                    panel["portals"][node] = target["id"]
        return self.panels


def partition_graph(graph, *, max_nodes=9, max_edges=9, opening_node=None):
    """Split supported edges into linked panels; every node has a neighbor on its own panel."""
    if max_nodes < 2 or max_edges < 1:
        raise ValueError("A graph panel needs space for two nodes and one edge.")
    atlas = _Atlas(connected_projection(graph), max_nodes, max_edges, opening_node)
    panels = atlas.build()
    displayed = set()
    for panel in panels:
        edges = set(panel["edge_ids"])
        if not edges or not edges <= atlas.endpoints.keys():
            raise ValueError(f"Graph panel {panel['id']} has missing or unsupported relationships.")
        endpoints = set().union(*(atlas.endpoints[key] for key in edges))
        if endpoints != set(panel["node_ids"]):
            raise ValueError(f"Each concept in graph panel {panel['id']} needs a cited neighbor on that panel.")
        displayed.update(edges)
    if displayed != atlas.endpoints.keys():
        raise ValueError("The graph panels do not cover every published relationship.")
    return panels
