from copy import deepcopy

import pytest
from test_domain_semantics import change, page
from test_schema_publication import add_loop, sample
from test_schema_review import TOPIC, revision, scoped_model, stage, store  # noqa: F401

from knowledge_catalog import domain_ontology as core
from knowledge_catalog.domain_ontology_tools import ontology_tools
from knowledge_catalog.domain_rdf_graph import connectivity_audit, project_graph
from knowledge_catalog.domain_report import report_snapshot
from knowledge_catalog.domains import DomainStore


def test_explain_isolation_in_the_proposal_and_released_topic(store):  # noqa: F811
    stage(store)
    rev = revision(store)
    proposal = core.preview_domain_ontology(store, "tools", TOPIC, rev, scoped_model())
    read = next(fn for fn in ontology_tools(store) if fn.__name__ == "read_domain_ontology")
    opts = {"domain_id": "tools", "topic_id": TOPIC, "view": "connectivity", "limit": 1}
    first = read(**opts, proposal_id=proposal["proposal_id"])
    assert first["connectivity"]["by_reason"] == {"scoped_canonical_relations_only": 2}
    assert first["total"] == 2 and first["next_offset"] == 1
    applied = core.apply_domain_ontology(store, "tools", TOPIC, rev, proposal["proposal_id"])
    page = read(**opts, revision=applied["analysis_revision"], offset=1)
    assert page["connectivity"] == first["connectivity"]
    assert page["rows"][0]["id"] != first["rows"][0]["id"]
    for row in first["rows"] + page["rows"]:
        assert row["scoped_relations"] == 1 and row["source_relations"] >= 1 and row["source_ids"]


def test_mapped_observations_and_local_edges_do_not_create_schema_edges():
    def node(key):
        return {"id": key, "label": key, "definition": key}

    bare = {"from_id": "a", "predicate": "refers-to", "to_id": "a"}
    bundle = {
        "domain_id": "d",
        "topic_id": "t",
        "analysis_revision": 1,
        "model": {
            "title": "Example",
            "concepts": [node(k) for k in "abc"],
            "relations": [{**bare, "evidence": []}],
            "mappings": [
                {"source_id": "s", "local_id": local, "canonical_id": "b", "match": "narrower"}
                for local in ("x", "y")
            ],
        },
        "sources": [
            {
                "source_id": "s",
                "relations": [{"from_id": "x", "to_id": "y"}],
                "observations": [{"local_id": "x"}],
            }
        ],
    }
    result = connectivity_audit(bundle)
    assert result["isolated_concepts"] == 3 and result["visible_concepts"] == 0
    loop, local, unmapped = result["rows"]
    assert (loop["id"], loop["reason"]) == ("a", "no_supported_neighbor")
    assert (local["id"], local["reason"], local["source_relations"], local["source_observations"]) == (
        "b",
        "source_relations_only",
        1,
        1,
    )
    assert unmapped["reason"] == "no_recorded_relation" and not unmapped["source_ids"]


@pytest.mark.parametrize("domain", ["tools", "workflows"])
def test_catalogued_graph_requires_the_direction_pins_and_mappings_of_its_own_witness(domain):
    bundle = {**sample(), "domain_id": domain, "topic_id": "tasks", "analysis_revision": 1}
    add_loop(bundle, 1, "router")
    supported = project_graph(bundle, layer="catalogued")
    previous = {e["id"] for e in supported["edges"]}
    source = bundle["model"]["relations"][0]
    for defect in ("wrong_subject", "wrong_predicate", "foreign_domain", "foreign_topic", "stale_stage", "bad_digest"):
        candidate = deepcopy(bundle)
        unsupported = deepcopy(source)
        if defect == "wrong_subject":
            unsupported["from_id"] = "router"
        elif defect == "wrong_predicate":
            unsupported["predicate"] = "inspects"
        else:
            field = {"foreign_domain":"domain_id", "foreign_topic":"topic_id", "stale_stage":"stage_id", "bad_digest":"sha256"}[defect]
            unsupported["evidence"][0][field] = "unrelated"
        candidate["model"]["relations"] = [unsupported] + candidate["model"]["relations"][1:]
        rendered = project_graph(candidate, layer="catalogued")
        assert {e["id"] for e in rendered["edges"]} == previous - {":".join(source[k] for k in ("from_id","predicate","to_id"))}
        ends = {n for e in rendered["edges"] for n in (e["from_id"], e["to_id"]) if e["from_id"] != e["to_id"]}
        assert {n["id"] for n in rendered["nodes"]} == ends
        assert "router" not in ends


def test_topicless_catalog_graph_and_report_share_exact_local_witnesses(tmp_path):
    store = DomainStore(tmp_path / "catalog.db")
    for name in ("tools", "workflows"):
        store.request_domain(name, name)
        store.semantic._save_web_pages(name, 1, [page()])
        edits = [change("ontology", "base"), change("ontology", "child", relation="is_a", target_id="base")]
        proposal = store.semantic.preview_semantic_changes(name, 2, edits)
        store.semantic.apply_semantic_changes(name, 2, proposal["proposal_id"])
    with store._transaction(write=True) as conn:
        conn.execute("UPDATE semantic_evidence SET quote='Missing passage' WHERE domain_id='workflows' AND kind='ontology' AND id='child'")
    for name, expected in (("tools", {"child"}), ("workflows", set())):
        detail = store.open_domain(name)
        assert set(detail["catalog_class_witnesses"]) == expected
        assert detail["catalog_class_witnesses"] == report_snapshot(store, name)["catalog_class_witnesses"]
