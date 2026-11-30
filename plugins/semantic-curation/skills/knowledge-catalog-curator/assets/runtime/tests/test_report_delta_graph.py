"""Check the subject/predicate/object graph of a review delta and its approved history."""

from copy import deepcopy
from io import BytesIO

import test_topic_exports
from pypdf import PdfReader
from report_navigation import flat_outline
from test_content_approval import approve
from test_domain_ontology import model, revision
from test_domain_rdf_graph import assert_atlas
from test_domain_rdf_graph import graph as sample_graph

from knowledge_catalog.domain_ontology import apply_domain_ontology, preview_domain_ontology
from knowledge_catalog.domain_rdf_graph import partition_graph
from knowledge_catalog.domain_report import build_domain_report, report_snapshot
from knowledge_catalog.domain_report_delta_graph import change_graphs

catalog = test_topic_exports.catalog


def page_for(pdf, label):
    heading = next(entry for entry in flat_outline(pdf) if entry.title == label)
    return pdf.get_destination_page_number(heading)


def test_pending_ontology_has_context_then_clickable_evidenced_arrows(catalog):
    snapshot = report_snapshot(catalog, "tools")
    rows = snapshot["approval_delta"]["rows"]
    group, = change_graphs(snapshot, rows)
    graph = group["graph"]
    assert group["change"] == "added"
    assert {node["id"] for node in graph["nodes"]} == {"worker", "task"}
    assert [edge["id"] for edge in graph["edges"]] == ["worker:executes:task"]
    edge_page = next(row["label"] for row in rows if row["category"] == "relation")
    table = "//bigquery.googleapis.com/projects/catalog-project/datasets/immutable_snapshot/tables/editorial_content_v1"
    pdf = PdfReader(BytesIO(build_domain_report(snapshot, approval_filter="pending_changes", google_table=table)))
    assert "catalog-project.immutable_snapshot.editorial_content_v1" in pdf.pages[0].extract_text()
    assert pdf.metadata.subject == table
    assert page_for(pdf, "Domain context") == 0 and page_for(pdf, "Ontology changes") == 1
    assert "Task runtimes in the assigned product guides." in pdf.pages[0].extract_text()
    graph_page = pdf.pages[1]
    text = graph_page.extract_text()
    assert "2 schema concepts" in text and "1 evidenced relationship" in text
    assert all(value in text for value in ("Worker", "executes", "Task", "proposed for addition"))
    assert all(subject["label"] not in text for subject in snapshot["ontology_models"]["task-runtimes"]["subjects"])
    evidence_page = pdf.pages[page_for(pdf, edge_page)]
    assert evidence_page.indirect_reference.idnum in {
        link.get_object()["/Dest"][0].idnum for link in graph_page["/Annots"]
    }
    assert "Evidence" in evidence_page.extract_text()
    assert all("Pending definitions:" in page.extract_text() for page in pdf.pages)


def test_unrelated_or_unpinned_changes_never_introduce_a_graph(catalog):
    snap = report_snapshot(catalog, "tools")
    changes = snap["approval_delta"]["rows"]
    assert change_graphs(snap, [r for r in changes if r["category"] != "relation"]) == []
    relation = deepcopy(next(row for row in changes if row["category"] == "relation"))
    relation["after"]["evidence"][0]["sha256"] = "9" * 64
    assert change_graphs(snap, [relation]) == []
    snap["ontology_models"]["task-runtimes"]["model"].pop("schema_review")
    assert change_graphs(snap, changes) == []


def test_removed_edge_uses_the_exact_archived_schema(catalog):
    approve(catalog, "tools", revision(catalog), baseline=True)
    candidate = model()
    candidate["relations"] = []
    candidate["schema_review"]["relations"] = []
    plan = preview_domain_ontology(catalog, "tools", "task-runtimes", revision(catalog), candidate)
    apply_domain_ontology(catalog, "tools", "task-runtimes", revision(catalog), plan["proposal_id"])
    snapshot = report_snapshot(catalog, "tools")
    rows = snapshot["approval_delta"]["rows"]
    assert [(row["category"], row["change"]) for row in rows] == [("analysis", "modified"), ("relation", "deleted")]
    group, = change_graphs(snapshot, rows)
    assert group["change"] == "deleted"
    assert group["keys"] == {"worker:executes:task": "topic/task-runtimes/relation/worker/executes/task"}
    pdf = PdfReader(BytesIO(build_domain_report(snapshot, approval_filter="pending_changes")))
    graph = pdf.pages[page_for(pdf, "Ontology changes")]
    assert "proposed for removal" in graph.extract_text()
    assert b"[4 3] 0 d" in graph.get_contents().get_data()
    assert "will be removed" in " ".join(page.extract_text() for page in pdf.pages)
    snapshot.pop("_approved_projection")
    assert change_graphs(snapshot, rows) == []


def test_first_reviewed_focus_opens_its_own_component_without_inventing_a_bridge():
    graph = sample_graph([("action", "uses", "tool"), ("tool", "reads", "dataset"),
                          ("tool", "loads", "plugin"), ("context", "includes", "memory")], focus=["context"])
    panels = partition_graph(graph, opening_node="context", max_nodes=3, max_edges=2)
    assert panels[0]["focus_id"] == "context" and set(panels[0]["node_ids"]) == {"context", "memory"}
    assert_atlas(graph, panels, 3, 2)
