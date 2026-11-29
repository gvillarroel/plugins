import json
from zipfile import ZipFile

import pytest
from rdflib import RDF, Graph, URIRef
from test_domain_ontology import create_domain, documents, model, revision, stage
from test_specimen_workflow import CASES, TOPIC

from knowledge_catalog.domain_ontology import apply_domain_ontology, preview_domain_ontology
from knowledge_catalog.domain_ontology_bundle import KC, build_ontology_bundle
from knowledge_catalog.domain_rdf_graph import rdf_iri
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.specimen_replay import main, replay_specimens


@pytest.fixture
def archive(tmp_path):
    store = DomainStore(tmp_path / "catalog.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    rev = revision(store)
    preview = preview_domain_ontology(store, "tools", TOPIC, rev, {**model(), "specimen_cases": CASES})
    rev = apply_domain_ontology(store, "tools", TOPIC, rev, preview["proposal_id"])["analysis_revision"]
    path = tmp_path / "topic.zip"
    path.write_bytes(build_ontology_bundle(store, "tools", TOPIC, rev))
    return path


def test_offline_replay_uses_turtle_and_detects_transferred_assertions(archive, tmp_path):
    with ZipFile(archive) as z:
        files = {k: z.read(k) for k in z.namelist()}
    assert replay_specimens(archive)["counts"] == {"pass": 3, "fail": 0, "unresolved": 0}
    assert json.loads(files["specimen-validation.json"])["status"] == "passed"
    graph = Graph().parse(data=files["data.ttl"], format="turtle")
    beta = URIRef(rdf_iri("tools", TOPIC, "subject", "beta"))
    gamma = URIRef(rdf_iri("tools", TOPIC, "subject", "gamma"))
    for obs in graph.subjects(RDF.type, KC.Observation):
        if graph.value(obs, KC.subject) == beta:
            graph.set((obs, KC.subject, gamma))
    files["data.ttl"] = graph.serialize(format="nt", encoding="utf-8")
    modified = tmp_path / "misattributed.zip"
    with ZipFile(modified, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    replay = replay_specimens(modified)
    assert replay["status"] == "failed"
    assert [
        (r["subject_id"], r["expected"], r["actual"]) for r in replay["rows"] if r["status"] == "fail"
    ] == [("beta", "absent", "unknown"), ("gamma", "unknown", "absent")]
    assert main([str(modified)]) == 1


def test_offline_suite_scope_and_exit_codes(archive, tmp_path):
    assert main([str(archive)]) == 0
    suite = {"domain_id": "tools", "topic_id": TOPIC, "specimen_cases": []}
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    assert main([str(archive), "--cases", str(path)]) == 2
    with pytest.raises(ValueError, match="same domain_id and topic_id"):
        replay_specimens(archive, {**suite, "domain_id": "elsewhere"})
