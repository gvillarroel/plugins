from copy import deepcopy

import pytest
from test_domain_ontology import apply, create_domain, documents, revision, stage

from knowledge_catalog.domain_ontology import current_ontology_models
from knowledge_catalog.domain_report_hierarchy import build_report_hierarchy


def test_evidence_note_is_retained_in_inventory_and_excluded_from_taxonomy_wbs():
    def row(key, role, parent=None):
        return {
            "id": key,
            "domain_id": "museum",
            "kind": "taxonomy",
            "subtype": role,
            "title": key,
            "evidence": {"relation": "broader" if parent else None, "target_id": parent},
        }

    records = [
        row("access", "Classification axis"),
        row("public", "Classification value", "access"),
        row("loan-note", "Evidence note", "access"),
        row("unfiled-note", "Evidence note"),
        row("drawings", "Art category"),
        row("pastels", "Art category", "drawings"),
    ]
    snap = {"domain": {"id": "museum"}, "items": records}
    projected = build_report_hierarchy(snap, {"taxonomy": records})["taxonomy"]
    assert {n["id"]: [c["id"] for c in n["children"]] for n in projected} == {
        "access": ["public"],
        "drawings": ["pastels"],
    }
    assert {r["id"] for r in snap["items"] if r["subtype"] == "Evidence note"} == {
        "loan-note",
        "unfiled-note",
    }


from knowledge_catalog.domains import DomainStore


def test_curated_topic_order_cited_states_and_independent_topic_namespaces(tmp_path):
    store = DomainStore(tmp_path / "domain.sqlite3")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    with store._transaction() as conn:
        snapshot = store._snapshot(conn, "tools")
        snapshot["ontology_models"] = current_ontology_models(conn, "tools")
    first = snapshot["ontology_models"]["task-runtimes"]
    first["model"]["report_groups"] = [
        dict(
            id="operations",
            label="Operations",
            definition="Execution building blocks.",
            concepts=["task", "worker"],
        )
    ]
    another = deepcopy(first)
    another["topic_id"] = "routing"
    another["model"]["report_groups"] = [
        dict(id="operations", label="Routing", definition="Request routing.", concepts=["gateway", "router"])
    ]
    snapshot["ontology_models"]["routing"] = another

    projected = build_report_hierarchy(snapshot, {})
    routing, topic = projected["topics"]
    assert routing["categories"][0]["label"] == "Routing"
    assert [n["id"] for n in topic["categories"][0]["nodes"]] == ["task", "worker"]
    assert [n["id"] for n in topic["categories"][1]["nodes"]] == ["gateway", "router"]
    assert routing["categories"][0]["anchor"] != topic["categories"][0]["anchor"]
    assert routing["nodes"]["worker"]["anchor"] != topic["nodes"]["worker"]["anchor"]

    # Related vocabulary does not transfer product observations; silence remains a missing key.
    assert topic["evidence_example"]["id"] == "worker"
    worker = topic["nodes"]["worker"]
    assert worker["subjects"] == {"alpha": "present", "beta": "absent"}
    assert topic["nodes"]["gateway"]["subjects"] == {}
    negative = next(o for o in worker["observations"] if o["state"] == "absent")
    assert negative["qualifier"] == "Reference product" and negative["locator"] == "p1"
    assert len(negative["sha256"]) == 64 and negative["quote"].startswith("Beta explicitly lacks")
    assert topic["relations"][0]["evidence"][0]["quote"] == worker["observations"][0]["quote"]
    snapshot["ontology_models"]["routing"]["domain_id"] = "other"
    with pytest.raises(ValueError, match="domain and topic"):
        build_report_hierarchy(snapshot, {})


def test_unclassified_or_multiply_classified_concepts_are_not_misassigned():
    records = [dict(id=k, label=k.title(), definition=k) for k in ("a", "b", "child", "shared", "other")]
    edges = [
        dict(from_id=child, predicate="is-a", to_id=parent, evidence=[])
        for child, parent in (("shared", "a"), ("shared", "b"), ("child", "b"))
    ]
    bundle = {
        "topic_id": "scope",
        "domain_id": "one",
        "sources": [],
        "subjects": [],
        "model": {"title": "Scope", "concepts": records, "relations": edges, "mappings": []},
    }
    snapshot = {"domain": {"id": "one"}, "items": [], "ontology_models": {"scope": bundle}}
    topic = build_report_hierarchy(snapshot, {})["topics"][0]
    members = {group["label"]: [n["id"] for n in group["nodes"]] for group in topic["categories"]}
    assert members == {
        "A": ["a"],
        "B": ["b", "child"],
        "Cross-classified concepts": ["shared"],
        "Additional concepts": ["other"],
    }
    assert topic["evidence_example"] is None
    assert build_report_hierarchy({**snapshot, "ontology_models": {}}, {}) == {
        "subjects": [],
        "topics": [],
        "taxonomy": [],
        "classes": [],
    }


def test_reviewed_subtype_map_preserves_both_parents_and_excludes_other_predicates_and_scopes():
    terms = [dict(id=key, label=key.title(), definition=key) for key in ("child", "a", "b", "specimen")]
    triples = [
        ("child", "is-a", "a", "schema"),
        ("child", "is_a", "b", "schema"),
        ("a", "uses", "b", "schema"),
        ("specimen", "is-a", "child", "observation"),
    ]
    edges = [dict(from_id=s, predicate=p, to_id=o) for s, p, o, _ in triples]
    model = {
        "title": "Categories",
        "concepts": terms,
        "relations": [{**e, "evidence": []} for e in edges],
        "mappings": [],
        "schema_review": {
            "concepts": [
                {
                    "id": t["id"],
                    "role": "specimen" if t["id"] == "specimen" else "schema",
                    "reason": "Reviewed",
                }
                for t in terms
            ],
            "relations": [
                {**e, "role": triple[-1], "reason": "Reviewed"} for e, triple in zip(edges, triples)
            ],
        },
    }
    bundle = dict(topic_id="scope", domain_id="one", sources=[], subjects=[], model=model)
    snapshot = dict(domain={"id": "one"}, items=[], ontology_models={"scope": bundle})

    def branches():
        topic = build_report_hierarchy(snapshot, {})["topics"][0]
        return {p["id"]: [c["id"] for c in children] for p, children in topic["subtype_branches"]}

    assert branches() == {"a": ["child"], "b": ["child"]}
    del model["schema_review"]
    assert branches() == {}
