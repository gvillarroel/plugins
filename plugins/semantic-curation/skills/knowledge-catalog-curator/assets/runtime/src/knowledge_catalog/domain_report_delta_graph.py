"""Graph only the evidenced relationships affected by a domain's pending editorial changes."""

from collections import defaultdict

from reportlab.platypus import PageBreak, Paragraph

from .domain_approval import approved_content_base
from .domain_rdf_graph import connected_projection, partition_graph, project_graph
from .domain_report import STYLES, _count_label, _internal, _p
from .domain_report_rdf import RDFPanel

LABELS = {"added": "Proposed additions", "modified": "Proposed modifications", "deleted": "Proposed removals"}


def _pins(rows):
    return {(r["source_id"], r["sha256"], r["locator"], r["quote"]) for r in rows
            if all(r.get(k) for k in ("source_id", "sha256", "locator", "quote"))}


def change_graphs(snapshot, rows):
    """Intersect ledger changes with the reviewed, evidenced schema from the same topic and version."""
    candidates = defaultdict(dict)
    for row in rows:
        if row["category"] != "relation" or row["change"] not in LABELS:
            continue
        side = "before" if row["change"] == "deleted" else "after"
        value = row.get(side) or {}
        attributes = value.get("attributes") or {}
        triple = tuple(attributes.get(k) for k in ("subject", "predicate", "object"))
        topic = row.get("topic_id")
        if not topic or not all(isinstance(term, str) and term for term in triple):
            continue
        key = f"topic/{topic}/relation/" + "/".join(triple)
        if key != row["key"]:
            raise ValueError("The pending relationship has a different topic or triple from its ledger key.")
        candidates[topic, row["change"]][triple] = (row["key"], _pins(value.get("evidence", [])))

    current = snapshot.get("ontology_models", {})
    archived, restored = approved_content_base(snapshot) if any(c == "deleted" for _, c in candidates) else ({}, set())
    result = []
    for (topic, change), changes in sorted(candidates.items(), key=lambda pair: (pair[0][0], list(LABELS).index(pair[0][1]))):
        bundle = (archived.get("ontology_models", {}) if change == "deleted" else current).get(topic)
        if not bundle or not bundle["model"].get("schema_review"):
            continue
        if (bundle["domain_id"], bundle["topic_id"]) != (snapshot["domain"]["id"], topic):
            raise ValueError("The pending graph belongs to a different domain or topic.")
        graph = project_graph(bundle)
        edges, keys = [], {}
        for edge in graph["edges"]:
            triple = (edge["from_id"], edge["predicate"], edge["to_id"])
            if triple not in changes:
                continue
            key, pins = changes[triple]
            if (change == "deleted" and key not in restored) or not pins.intersection(_pins(edge["evidence"])):
                continue
            edges.append(edge)
            keys[edge["id"]] = key
        if edges:
            endpoints = {key for edge in edges for key in (edge["from_id"], edge["to_id"])}
            nodes = [node for node in graph["nodes"] if node["id"] in endpoints]
            memberships = {node.get("group_id") for node in nodes}
            subset = connected_projection({
                **graph, "edges": edges, "nodes": nodes, "omitted_nodes": [],
                "map_focus": [key for key in graph["map_focus"] if key in endpoints],
                "groups": [group for group in graph["groups"] if group["id"] in memberships],
            })
            result.append({"topic": topic, "change": change, "graph": subset, "keys": keys})
    return result


def add_change_graphs(story, groups, sources):
    for index, group in enumerate(groups):
        graph, change = group["graph"], group["change"]
        nodes = {n["id"]: n for n in graph["nodes"]}
        edges = {e["id"]: e for e in graph["edges"]}
        opening = next(iter(graph["map_focus"]), None)
        panels = partition_graph(graph, max_nodes=7, max_edges=7, opening_node=opening)
        numbers = {p["id"]: n for n, p in enumerate(panels, 1)}
        prefix = f"delta-graph-{index}-"
        evidence = {eid: sources.changed[key] for eid, key in group["keys"].items()}
        for index_on_graph, panel in enumerate(panels, 1):
            story.append(PageBreak())
            heading = _p("Ontology changes" if index_on_graph == 1 else panel["title"], "section")
            heading.section_key = prefix + panel["id"]
            story.append(heading)
            story.append(_p(f"{graph['title']} · {LABELS[change]} · Graph {index_on_graph} of {len(panels)}", "eyebrow"))
            story.append(_p(f"{_count_label(len(nodes), 'schema concept')} · "
                            f"{_count_label(len(edges), 'evidenced relationship')} across these sheets", "deck"))
            links = {}
            for key in panel["node_ids"]:
                if key in panel["portals"]:
                    links[key] = prefix + panel["portals"][key]
                elif anchor := sources.changed.get(f"topic/{group['topic']}/concept/{key}"):
                    links[key] = anchor
            story.append(RDFPanel(panel, nodes, [edges[key] for key in panel["edge_ids"]],
                                  links, numbers, evidence, change=change))
            style = {"added": "Burgundy arrows show relationships proposed for addition.",
                     "modified": "Dark arrows show relationships with proposed changes to their recorded details.",
                     "deleted": "Dashed gray arrows show previously approved relationships proposed for removal."}[change]
            story.append(_p(style + " Select a predicate for its change and source evidence.", "small"))
            navigation = []
            for direction, label in (("previous_id", "Previous sheet"), ("next_id", "Next sheet")):
                if target := panel[direction]:
                    navigation.append(_internal(prefix + target, f"{label} · {numbers[target]}"))
            navigation.append(_internal("delta-summary", "Domain context"))
            story.append(Paragraph(" &nbsp; · &nbsp; ".join(navigation), STYLES["small"]))
