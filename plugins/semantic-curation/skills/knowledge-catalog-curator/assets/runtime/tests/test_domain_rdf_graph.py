import json
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from rdflib import RDF, Graph, Namespace, URIRef
from test_domain_ontology import apply, create_domain, documents, revision, stage

from knowledge_catalog.domain_ontology_bundle import build_ontology_bundle
from knowledge_catalog.domain_rdf_graph import connected_groups, connected_projection, partition_graph, project_graph, rdf_iri, witness_counts
from knowledge_catalog.domains import DomainStore


def test_repeated_capture_and_distinct_locators_are_counted_separately():
    first = {"source_id": "guide", "sha256": "text-a", "locator": "p1", "quote": "original"}
    mirror = {**first, "source_id": "guide-mirror"}
    rows = [first, mirror, {**first, "quote": "other words in p1"}, {**first, "locator": "p2"}]
    assert witness_counts(rows) == {
        "evidence_count": 4, "source_count": 2, "document_content_count": 1, "cited_passage_count": 2
    }
    # Matching quoted text can occur in two genuinely different captures.
    assert witness_counts([first, {**mirror, "sha256": "text-b"}])["cited_passage_count"] == 2


def test_weak_groups_keep_directed_parallel_arrows_and_ignore_uncited_bridges():
    graph = {"nodes": [{"id": n, "label": n.upper()} for n in "abcdef"], "edges": [
        {"from_id": a, "predicate": p, "to_id": b, "evidence_count": count, "document_content_count": docs}
        for a, p, b, count, docs in [("b","hosts","a",3,1), ("b","can-read","a",2,2), ("c","uses","b",1,1),
                                     ("e","uses","d",1,1), ("a","bridges","d",0,0), ("f","uses","f",1,1)]
    ]}
    groups = connected_groups(graph)
    assert [(g["anchor_id"],g["node_ids"],g["node_count"],g["edge_count"]) for g in groups] == [
        ("a",["a","b","c"],3,3), ("d",["d","e"],2,1)]
    assert groups[0]["representative"] == dict(from_id="b",predicate="can-read",to_id="a",from_label="B",to_label="A")
    assert connected_groups({k:list(reversed(v)) for k,v in graph.items()}) == groups
    assert connected_groups({"nodes":graph["nodes"],"edges":[]}) == []


def test_projection_is_the_exported_canonical_graph_with_cited_edges(tmp_path):
    store = DomainStore(tmp_path / "domain.sqlite")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    archive = build_ontology_bundle(store, "tools", "task-runtimes", revision(store))
    with ZipFile(BytesIO(archive)) as z:
        bundle = json.loads(z.read("analysis.json"))
        terminology = Graph().parse(data=z.read("ontology.ttl"), format="turtle")
    g = project_graph(bundle)
    terms = {n["id"]: URIRef(n["iri"]) for n in g["nodes"]}
    vocab = Namespace("urn:knowledge-catalog:vocabulary:")
    assert set(terms.values()) == set(terminology.subjects(RDF.type, vocab.CanonicalConcept))
    assert {(terms[e["from_id"]], URIRef(e["predicate_iri"]), terms[e["to_id"]]) for e in g["edges"]} == {
        triple for triple in terminology if triple[0] in terms.values() and triple[2] in terms.values()
    }
    (edge,) = g["edges"]
    (witness,) = edge["evidence"]
    assert edge["evidence_count"] == edge["source_count"] == 1
    assert edge["document_content_count"] == edge["cited_passage_count"] == 1
    assert witness["source_id"] == "alpha-reference" and witness["quote"] == documents()[0]["text"]
    assert witness["locator"] == "p1" and witness["sha256"] == documents()[0]["sha256"]
    slim = project_graph(bundle, include_evidence=False)
    assert slim["nodes"] == g["nodes"]
    assert slim["edges"] == [{k: v for k, v in edge.items() if k != "evidence"}]
    assert rdf_iri("d", "t", "edge", "two words", 0) == "urn:knowledge-catalog:d:t:edge:two%20words:0"
    other = project_graph({**bundle, "domain_id": "another"})
    assert {n["iri"] for n in other["nodes"]}.isdisjoint({str(v) for v in terms.values()})


def graph(rows, *, focus=(), isolated=()):
    edges = [
        dict(id=":".join(row), from_id=row[0], predicate=row[1], to_id=row[2], evidence_count=1)
        for row in rows
    ]
    ids = set(isolated).union(*(set((a, b)) for a, _, b in rows))
    nodes = [dict(id=k, label=k.title()) for k in sorted(ids)]
    return dict(nodes=nodes, edges=edges, map_focus=list(focus))


def assert_atlas(g, panels, max_nodes, max_edges):
    projected = connected_projection(g)
    edges = {e["id"]: e for e in projected["edges"]}
    sheets = {p["id"]: p for p in panels}
    assert {k for p in panels for k in p["edge_ids"]} == edges.keys()
    assert {k for p in panels for k in p["node_ids"]} == {n["id"] for n in projected["nodes"]}
    for i, panel in enumerate(panels):
        nodes, ids = set(panel["node_ids"]), set(panel["edge_ids"])
        assert len(nodes) == len(panel["node_ids"]) <= max_nodes
        assert len(ids) == len(panel["edge_ids"]) <= max_edges
        assert all({edges[k]["from_id"], edges[k]["to_id"]} <= nodes for k in ids)
        assert nodes == {edges[k][endpoint] for k in ids for endpoint in ("from_id", "to_id")}
        assert panel["previous_id"] == (panels[i - 1]["id"] if i else None)
        assert panel["next_id"] == (panels[i + 1]["id"] if i < len(panels) - 1 else None)
        for node, dest in panel["portals"].items():
            assert node in nodes and node in sheets[dest]["node_ids"] and dest != panel["id"]


def test_reviewed_gateway_ends_the_overview_and_opens_its_complete_branch():
    g = graph(
        [
            ("agent", "discovers", "registry"),
            ("registry", "lists", "plugin"),
            ("agent", "uses", "tool"),
            ("worker", "hosts", "agent"),
            ("plugin", "provides", "commands"),
            ("plugin", "packages", "skill"),
            ("plugin", "declares", "dependency"),
            ("plugin", "calls", "server"),
            ("extension", "is-a", "plugin"),
            ("server", "exposes", "tool"),
            ("server", "returns", "result"),
            ("dependency", "identifies", "package"),
        ],
        focus=["plugin"],
    )
    original = deepcopy(g)
    sheets = partition_graph(g, max_nodes=7, max_edges=8)
    assert g == original
    assert sheets == partition_graph(
        {**g, "nodes": g["nodes"][::-1], "edges": g["edges"][::-1]}, max_nodes=7, max_edges=8
    )
    assert_atlas(g, sheets, 7, 8)
    main = sheets[0]
    plugin_edges = {e["id"] for e in g["edges"] if "plugin" in (e["from_id"], e["to_id"])}
    assert len(plugin_edges & set(main["edge_ids"])) == 1
    detail = next(p for p in sheets if p["id"] == main["portals"]["plugin"])
    assert detail["focus_id"] == "plugin" and plugin_edges <= set(detail["edge_ids"])


def test_every_node_on_dense_print_panels_has_a_cited_edge_to_another_node():
    ids = [f"n{i}" for i in range(7)]
    rows = [(a, "links", b) for a in ids for b in ids]
    rows += [(a, "uses", "n0") for a in ids] + [("unrelated", "precedes", "another")]
    g = graph(rows, focus=["n0"], isolated=["alone", "also-alone", "separate"])
    sheets = partition_graph(g, max_nodes=4, max_edges=4)
    assert_atlas(g, sheets, 4, 4)
    main = sheets[0]
    assert len([e for e in main["edge_ids"] if e.startswith("n0:") or e.endswith(":n0")]) == 1
    first_branch = main["portals"]["n0"]
    focus_pages = [s for s in sheets if s["focus_id"] == "n0"]
    assert len(focus_pages) > 1 and focus_pages[0]["id"] == first_branch
    assert {e["id"] for e in connected_projection(g)["edges"] if "n0" in (e["from_id"], e["to_id"])} <= {
        key for p in focus_pages for key in p["edge_ids"]
    }
    assert all(p["kind"] != "isolates" for p in sheets)


def test_small_unconnected_empty_and_isolated_graphs():
    small = graph([("one", "has", "two"), ("three", "knows", "three")], isolated=["four"])
    panels = partition_graph(small)
    assert len(panels) == 1 and panels[0]["kind"] == "overview"
    assert_atlas(small, panels, 9, 9)
    assert partition_graph(graph([])) == []
    isolated = graph([], isolated=list("abcdefg"))
    sheets = partition_graph(isolated, max_nodes=3)
    assert_atlas(isolated, sheets, 3, 9)
    assert sheets == []
    with pytest.raises(ValueError):
        partition_graph(small, max_nodes=1)


@pytest.mark.parametrize("problem", ["orphan", "invented-edge", "dropped-page"])
def test_partition_checks_each_finished_panel_before_export(monkeypatch, problem):
    from knowledge_catalog.domain_rdf_graph import _Atlas

    g = graph([("branch", "lends", "book"), ("reader", "holds", "card")])
    panel = {"id": "graph-1", "node_ids": ["branch", "book"], "edge_ids": ["branch:lends:book"]}
    if problem == "orphan":
        panel["node_ids"].append("reader")
    elif problem == "invented-edge":
        panel["edge_ids"].append("branch:holds:reader")
    monkeypatch.setattr(_Atlas, "build", lambda self: [panel])
    with pytest.raises(ValueError, match={"orphan":"cited neighbor","invented-edge":"unsupported",
                                          "dropped-page":"cover every"}[problem]):
        partition_graph(g)


def test_fragment_titles_use_distinct_complete_labels_from_separate_components():
    rows = [(f"parent-{i}", "has", f"child-{i}") for i in range(7)]
    g = graph(rows)
    long_label = "Resident responsible for the complete allocation of municipal water permits"
    for node in g["nodes"]:
        node["label"] = long_label if node["id"].startswith("parent") else "Area " + node["id"][-1]
    panels = partition_graph(g)
    assert_atlas(g, panels, 9, 9)
    labels = {n["id"]: n["label"] for n in g["nodes"]}
    merged = [p for p in panels if "title_node_ids" in p]
    assert merged
    for panel in merged:
        left, right = panel["title_node_ids"]
        assert left[-1] != right[-1]
        assert panel["title"] == f"{labels[left]} · {labels[right]}"
        assert len(panel["title"]) <= 48
    for node in g["nodes"]:
        node["label"] = long_label
    identical = [p for p in partition_graph(g) if "title_node_ids" in p]
    assert identical and all(p["title"] == long_label for p in identical)


def test_projection_excludes_dangling_and_unsupported_edges_and_preserves_inventory():
    data = graph([("a", "has", "b"), ("c", "near", "b"), ("d", "tracks", "d")], focus=["a", "c"])
    data["edges"][1]["evidence_count"] = 0
    data["edges"].append(dict(id="foreign", from_id="c", to_id="outside", evidence_count=2))
    projected = connected_projection(data)
    assert {n["id"] for n in projected["nodes"]} == {"a", "b"}
    assert projected["total_concepts"] == 4 and projected["map_focus"] == ["a"]
    assert {n["id"] for n in projected["omitted_nodes"]} == {"c", "d"}
    assert connected_projection(projected) == projected
    assert_atlas(data, partition_graph(data, max_edges=1), 9, 1)
