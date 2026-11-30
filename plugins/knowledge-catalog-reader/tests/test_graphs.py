import asyncio
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from test_reader import ALPHA, BETA, SHA, book, cloud
from test_records import checksum
from graphs import read_catalog_graph
from ontology_projection.domain_rdf_graph import project_graph


KEY = "topic/runtime-model/analysis"
PLUGIN = Path(__file__).resolve().parents[1]
CANONICAL = PLUGIN.parent / "semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog"


def analysis():
    terms = [{"id": k, "label": label, "definition": f"The definition of {label}."} for k, label in
             [("agent", "Agent"), ("memory", "Memory"), ("orphan", "Observation store"), ("specimen-f", "Specimen F")]]
    triple = {"from_id": "agent", "predicate": "reads", "to_id": "memory"}
    source = {"source_id": "manual", "sha256": SHA, "status": "analyzed", "note": "Source reviewed.",
              "concepts": [dict(t, locator="p1", quote=t["label"]) for t in terms],
              "relations": [{**triple, "locator": "p2", "quote": "An agent reads memory."}], "observations": []}
    model = {"title": "Memory model", "subjects": ["specimen-f"], "concepts": terms,
             "mappings": [{"source_id": "manual", "local_id": t["id"], "canonical_id": t["id"], "match": "exact"}
                          for t in terms],
             "relations": [{**triple, "evidence": [{**triple, "source_id": "manual"}]}],
             "schema_review": {"aliases": ["Concrete Example"],
                               "concepts": [{"id": t["id"], "role": "schema" if t["id"] != "specimen-f" else "specimen",
                                             "reason": "Reviewed in the glossary."} for t in terms],
                               "relations": [{**triple, "role": "schema", "reason": "Applies to the class."}]}}
    return [model, [source], [{"id": "specimen-f", "label": "Specimen F"}], []]


def editorial(value, status="pending", change="added"):
    return {**book(status, change=change), "content_key": KEY, "label": "Memory model", "category": "analysis",
            "value": value, "content_sha256": checksum(value) if value is not None else None,
            "approved_revision": 4 if status == "approved" else None}


class Catalog:
    def __init__(self, row, domains=(ALPHA,)):
        self.row, self.domains = row, list(domains)
        self.calls = []

    async def __call__(self, name, args):
        self.calls.append((name, args))
        if name == "list_domains":
            return {"domains": self.domains}
        assert name == "read_google_domain_content" and args["domain_id"] == "alpha"
        assert args["content_key"] == KEY and args["expected_revision"] == 8 and args["include_values"] is True
        rows = [self.row] if self.row and self.row["approval_status"] == args["status"] else []
        return {**cloud(*rows), "limit": 1}


def read(row, **args):
    return asyncio.run(read_catalog_graph(Catalog(row), **{"reference": "@alpha", "content_key": KEY,
                         "revision": 8, "status": "pending", **args}))


@pytest.mark.parametrize("status,change", [("approved", None), ("pending", "added"), ("pending", "modified")])
def test_exact_editorial_version_yields_curator_graph_no_specimens_or_disconnected_concepts(status, change):
    value = analysis()
    row = editorial(value, status, change)
    actual = read(row, status=status, reference="kc-domain://projects/alpha-project/locations/us-east1/domains/alpha")
    assert (actual["state"], actual["origin"], actual["content_key"], actual["revision"]) == (
        "ontology_graph", "google_snapshot", KEY, 8)
    assert actual["approval_scope"] == "analysis_record" and actual["approval_status"] == actual["status"] == status
    assert actual["storage"]["sha256"] == row["content_sha256"]
    assert actual["storage"]["table"].endswith("kc_alpha_r8_112233445566/tables/editorial_content_v1")
    assert actual["schema_review"]["status"] == "passed"
    graph = actual["graph"]
    source_graph = project_graph(dict(domain_id="alpha", topic_id="runtime-model", analysis_revision=None,
                          model=value[0], sources=value[1], subjects=value[2], patterns=value[3]), include_evidence=False)
    preview = graph["edges"][0].pop("passage_previews")
    assert preview == [{"source_id": "manual", "source_title": "manual", "source_url": "", "sha256": SHA,
                        "locator": "p2", "quote": "An agent reads memory.", "quote_truncated": False}]
    assert graph == {**source_graph, "summary": {"node_count": 2, "edge_count": 1, "predicate_count": 1,
                                                "connected_component_count": 1, "omitted_node_count": 1}}
    assert graph["analysis_revision"] is None and all(n["degree"] > 0 and n["role"] == "schema" for n in graph["nodes"])
    assert {n["id"] for n in graph["nodes"]} == {"agent", "memory"}
    assert {n["id"] for n in graph["omitted_nodes"]} == {"orphan"}
    edge, = graph["edges"]
    assert (edge["from_id"], edge["predicate"], edge["to_id"]) == ("agent", "reads", "memory")
    assert edge["evidence_count"] == edge["cited_passage_count"] == 1 and "evidence" not in edge
    assert "approval_status" not in edge and all("approval_status" not in n for n in graph["nodes"])


def test_edge_previews_are_scoped_to_local_source_assertions_and_bounded_without_losing_total():
    raw = analysis()
    model, sources = raw[:2]
    original = deepcopy(model["mappings"])
    for i in range(1, 5):
        sid = f"study-{i}"
        source = deepcopy(sources[0])
        source.update(source_id=sid, title=f"Study {i}", url=f"https://example.org/study/{i}")
        source["relations"][0]["quote"] = "📖" * 405 + str(i)
        source["relations"][0]["locator"] = f"page {i}"
        sources.append(source)
        model["mappings"].extend({**m, "source_id": sid} for m in original)
        relation = model["relations"][0]
        relation["evidence"].append({**relation["evidence"][0], "source_id": sid})
    edge, = read(editorial(raw))["graph"]["edges"]
    assert edge["evidence_count"] == edge["source_count"] == 5
    assert [p["source_id"] for p in edge["passage_previews"]] == ["manual", "study-1", "study-2"]
    second = edge["passage_previews"][1]
    assert second["quote_truncated"] and second["quote"] == "📖" * 400 and second["locator"] == "page 1"


def test_pane_pages_preserve_the_verified_graph_labels_definitions_predicates_and_approval():
    raw = analysis()
    for concept in raw[0]["concepts"]:
        concept["definition"] = "ñ" * 3000
    row = editorial(raw)
    full = read(row)
    nodes, edges, offsets = [], [], []
    offset = 0
    while offset is not None:
        offsets.append(offset)
        page = read(row, projection="pane", offset=offset)
        metadata = page["projection"]
        assert metadata["offset"] == offset and metadata["sha256"] == row["content_sha256"]
        assert metadata["node_count"] == 2 and metadata["edge_count"] == 1
        assert page["status"] == page["approval_status"] == "pending" and page["domain"]["reference"] == full["domain"]["reference"]
        nodes.extend(page["graph"]["nodes"])
        edges.extend(page["graph"]["edges"])
        offset = metadata["next_offset"]
    assert offsets == [0, 1]
    assert nodes == [{k: n[k] for k in ("id", "label", "definition")} for n in full["graph"]["nodes"]]
    assert edges == [{k: e[k] for k in ("from_id", "predicate", "to_id")} for e in full["graph"]["edges"]]
    assert "projection" not in full and full["graph"]["edges"][0]["passage_previews"]
    for invalid in ({"offset": 1}, {"projection": "pane", "offset": -1}, {"projection": "pane", "offset": 3}):
        with pytest.raises(ValueError):
            read(row, **invalid)


def test_strict_schema_gate_distinguishes_unreviewed_specimen_leak_missing_witness_and_no_connections():
    raw = analysis()
    del raw[0]["schema_review"]
    unreviewed = read(editorial(raw))
    assert (unreviewed["state"], unreviewed["reason"]) == ("graph_unavailable", "unreviewed")
    assert "graph" not in unreviewed
    for label in ("Specimen F", "ConcreteExampleGateway"):
        raw = analysis()
        raw[0]["concepts"][0]["definition"] = "A setting from " + label
        result = read(editorial(raw))
        assert result["reason"] == "schema_review_failed" and result["schema_review"]["issue_counts"]["specimen_name"]
        assert "graph" not in result
    raw = analysis()
    raw[1][0]["relations"][0]["quote"] = ""
    missing = read(editorial(raw))
    assert missing["reason"] == "unwitnessed_relations" and missing["invalid_relation_count"] == 1
    raw = analysis()
    raw[0]["relations"] = raw[0]["schema_review"]["relations"] = []
    disconnected = read(editorial(raw))
    assert disconnected["reason"] == "no_witnessed_connections"
    assert disconnected["graph"]["nodes"] == disconnected["graph"]["edges"] == []


def test_deleted_missing_legacy_digest_malformed_and_ambiguous_records():
    for status, change, digest, reason in [("pending", "deleted", None, "deleted"), ("approved", None, SHA, "digest_only")]:
        row = {**editorial(None, status, change), "content_sha256": digest}
        observed = read(row, status=status)
        assert (observed["state"], observed["reason"]) == ("graph_unavailable", reason) and "graph" not in observed
        assert observed["storage"]["sha256"] == digest
    assert read(None)["state"] == "record_not_found"
    assert read(editorial(analysis()), status="approved")["state"] == "record_not_found"
    for value in ([], [None, [], [], []], [{}, [], [], None]):
        assert read(editorial(value))["reason"] == "invalid_analysis"
    backend = Catalog(None, (ALPHA, BETA))
    selected = asyncio.run(read_catalog_graph(backend, "Science", KEY, 8, "pending"))
    assert selected["state"] == "ambiguous" and len(backend.calls) == 1


@pytest.mark.parametrize("path", [(0, "relations", 0, "evidence", 0), (0, "mappings", 0), (1, 0), (1, 0, "relations", 0),
                                  (2, 0), (0, "concepts", 0)])
@pytest.mark.parametrize("key", ["domain_id", "topic_id"])
def test_foreign_pin_rejected_even_when_entire_value_has_valid_hash(path, key):
    raw = analysis()
    value = raw
    for part in path:
        value = value[part]
    value[key] = "somewhere-else"
    with pytest.raises(ValueError, match="different domain or topic"):
        read(editorial(raw))


def test_unpinned_source_wrong_hash_duplicate_identity_and_forged_claims():
    raw = analysis()
    raw[0]["relations"][0]["evidence"][0]["sha256"] = "b" * 64
    assert read(editorial(raw))["reason"] == "unwitnessed_relations"
    raw = analysis()
    raw[1].append(deepcopy(raw[1][0]))
    assert read(editorial(raw))["reason"] == "invalid_analysis"
    raw = analysis()
    raw[0]["concepts"][0]["approval_status"] = "approved"
    result = read(editorial(raw))
    assert all("approval_status" not in n for n in result["graph"]["nodes"])
    row = editorial(analysis())
    with pytest.raises(ValueError, match="SHA-256"):
        read({**row, "content_sha256": SHA})
    with pytest.raises(ValueError, match="ontology analysis"):
        read({**row, "category": "concept"})
    with pytest.raises(ValueError, match="topic/"):
        read(row, content_key="topic/runtime-model/concept/memory")
    with pytest.raises(ValueError, match="published"):
        read(row, origin="workspace")


def test_specimen_classifications_supply_aliases_and_missing_specimen_assignments_are_rejected():
    raw = analysis()
    raw[0]["concepts"][-1]["label"] = "Code Example Studio"
    raw[0]["concepts"][0]["definition"] = "An adapter for CodeExampleStudio."
    assert read(editorial(raw))["reason"] == "schema_review_failed"
    raw = analysis()
    raw[0]["specimen_cases"] = [{"subject_id": "unknown-specimen"}]
    assert read(editorial(raw))["reason"] == "invalid_analysis"


@pytest.mark.parametrize("path,value", [((0, "concepts", 0, "label"), ""), ((0, "concepts", 0, "definition"), 5),
                                       ((1, 0, "relations", 0, "quote"), 2), ((1, 0, "relations", 0, "locator"), True)])
def test_invalid_or_blank_projected_terms_and_nontextual_witnesses_are_never_emitted(path, value):
    raw = analysis()
    item = raw
    for k in path[:-1]:
        item = item[k]
    item[path[-1]] = value
    assert read(editorial(raw))["reason"] == "invalid_analysis"


def test_desktop_bundles_exact_curator_algorithms_without_curator_install(tmp_path):
    bundle = tmp_path / "reader.mcpb"
    subprocess.run([sys.executable, str(PLUGIN / "scripts/package_desktop.py"), str(bundle)], check=True)
    with ZipFile(bundle) as archive:
        for name in ["domain_rdf_graph.py", "domain_schema_review.py"]:
            path = "ontology_projection/" + name
            assert archive.read(path) == (PLUGIN / "server" / path).read_bytes() == (CANONICAL / name).read_bytes()
        archive.extractall(tmp_path / "installed")
    subprocess.run([sys.executable, "-c", "from graphs import read_catalog_graph"], cwd=tmp_path / "installed", check=True)
