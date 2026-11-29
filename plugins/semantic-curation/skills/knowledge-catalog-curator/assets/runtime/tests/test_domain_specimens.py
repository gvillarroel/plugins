from copy import deepcopy

import pytest
from test_domain_ontology import apply, create_domain, documents, revision, stage

from knowledge_catalog.domain_ontology import read_domain_ontology
from knowledge_catalog.domain_specimens import SpecimenCase, validate_specimens
from knowledge_catalog.domains import DomainStore


@pytest.fixture
def bundle(tmp_path):
    store = DomainStore(tmp_path / "specimens.sqlite")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    return read_domain_ontology(store, "tools", "task-runtimes", "model")["model"]


def case(case_id="alpha-worker", subject="alpha", concept="worker", expected="present", **fields):
    return dict(id=case_id, subject_id=subject, concept_id=concept, expected=expected, **fields)


def test_expected_results_are_independent_of_evidence_and_replay_detects_a_regression(bundle):
    suite = [
        case(rationale="The reference guide explicitly describes a worker."),
        case("beta-worker", "beta", expected="absent"),
        case("gamma-worker", "gamma", expected="unknown"),
        case("beta-gateway", "beta", "gateway", expected="unknown"),
    ]
    result = validate_specimens(bundle, suite)
    assert result["status"] == "passed" and result["passed"] is True
    assert result["analysis_revision"] == bundle["analysis_revision"]
    assert result["counts"] == {"pass": 4, "fail": 0, "unresolved": 0}
    assert result["coverage"] == {
        "subjects_tested": 3,
        "subjects_total": 3,
        "concepts_tested": 2,
        "concepts_total": 4,
        "untested_subject_ids": [],
    }
    first, beta, gamma, gateway = result["rows"]
    assert (first["subject_label"], first["concept_label"]) == ("Alpha", "Worker")
    assert first["rationale"] == suite[0]["rationale"]
    assert {obs["source_id"] for obs in first["evidence"]} == {"alpha-reference", "alpha-mirror"}
    assert all(obs["subject_id"] == "alpha" for obs in first["evidence"])
    assert [(o["quote"], o["locator"], o["sha256"]) for o in beta["evidence"]] == [
        (documents()[1]["text"], "p1", documents()[1]["sha256"])
    ]
    assert gamma["evidence"] == gateway["evidence"] == []

    changed = deepcopy(bundle)
    for mapping in changed["model"]["mappings"]:
        if mapping["source_id"].startswith("alpha") and mapping["local_id"] == "worker":
            mapping["match"] = "narrower"
    report = validate_specimens(changed, suite)
    assert report["status"] == "failed" and report["counts"]["fail"] == 1
    assert report["rows"][0]["expected"] == "present" and report["rows"][0]["actual"] == "unknown"
    assert not report["rows"][0]["evidence"]


def test_exact_observation_scope_preserves_conflict_and_distinct_specimens(bundle):
    source = next(s for s in bundle["sources"] if s["source_id"] == "alpha-reference")
    base = source["observations"][0]
    source["observations"].extend(
        [
            {**base, "state": "absent", "qualifier": "Local extension"},
            {**base, "state": "conditional", "qualifier": "Remote extension requires activation"},
            {**base, "subject_id": "beta", "state": "present", "qualifier": "Specific Beta configuration"},
        ]
    )
    source_scope = {"source_id": source["source_id"], "local_id": base["local_id"]}
    suite = [
        case(expected="conflict", scope=source_scope),
        case("local", expected="absent", scope={**source_scope, "qualifier": "Local extension"}),
        case("remote", expected="conditional", scope={"qualifier": "Remote extension requires activation"}),
        case("beta", subject="beta", scope={**source_scope, "qualifier": "Specific Beta configuration"}),
        case("invalid-qualifier", expected="unknown", scope={"qualifier": "Specific Beta configuration"}),
        case("unknown-within-source", subject="gamma", expected="unknown", scope=source_scope),
    ]
    report = validate_specimens(bundle, suite)
    assert [r["actual"] for r in report["rows"]] == [
        "conflict",
        "absent",
        "conditional",
        "present",
        None,
        "unknown",
    ]
    assert report["counts"] == {"pass": 5, "fail": 0, "unresolved": 1}
    assert sorted(o["state"] for o in report["rows"][0]["evidence"]) == ["absent", "conditional", "present"]
    assert report["rows"][4]["status"] == "unresolved"
    assert report["rows"][5]["evidence"] == []


def test_misses_and_missing_scope_references_cannot_pass_an_unknown_control(bundle):
    suite = [
        case("unknown-subject", subject="omega", expected="unknown"),
        case("unknown-concept", concept="missing", expected="unknown"),
        case("unknown-source", expected="unknown", scope={"source_id": "foreign"}),
        case("unavailable-source", expected="unknown", scope={"source_id": "private-manual"}),
        case(
            "missing-local", expected="unknown", scope={"source_id": "beta-reference", "local_id": "foreign"}
        ),
        case("typo-scope", expected="unknown", scope={"qualifier": "Reference products"}),
        case("wrong-local", expected="unknown", scope={"source_id": "beta-reference", "local_id": "router"}),
    ]
    empty = validate_specimens(bundle, [])
    assert empty["status"] == "untested" and empty["passed"] is None and empty["total"] == 0
    failed = validate_specimens(bundle, suite)
    assert failed["counts"]["unresolved"] == 7
    assert failed["coverage"]["subjects_tested"] == failed["coverage"]["concepts_tested"] == 0
    assert all(row["actual"] is None and row["reason"] and not row["evidence"] for row in failed["rows"])
    related_control = case(
        "related-local",
        subject="beta",
        concept="gateway",
        expected="unknown",
        scope={"source_id": "beta-reference", "local_id": "router"},
    )
    assert validate_specimens(bundle, [related_control])["passed"]


def test_invalid_or_ambiguous_suites_are_rejected(bundle):
    assert validate_specimens(bundle, [SpecimenCase(**case())])["passed"]
    for invalid in (
        None,
        [case(), case()],
        [case(expected="unsupported")],
        [case(scope={})],
        [case(scope={"local_id": "worker"})],
        [case(scope={"topic_id": "other"})],
        [case(domain_id="foreign")],
    ):
        with pytest.raises(ValueError):
            validate_specimens(bundle, invalid)
