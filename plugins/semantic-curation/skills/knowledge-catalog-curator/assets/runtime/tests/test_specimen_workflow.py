import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from test_domain_ontology import create_domain, documents, model, revision, stage

from knowledge_catalog import domain_ontology as ontology
from knowledge_catalog.domain_ontology_bundle import build_ontology_bundle
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore

TOPIC = "task-runtimes"
SCOPE = {"domain_id": "tools", "topic_id": TOPIC}
CASES = [
    {"id": "alpha-uses-worker", "subject_id": "alpha", "concept_id": "worker", "expected": "present"},
    {"id": "beta-no-worker", "subject_id": "beta", "concept_id": "worker", "expected": "absent"},
    {"id": "gamma-undocumented", "subject_id": "gamma", "concept_id": "worker", "expected": "unknown"},
]


@pytest.fixture
def store(tmp_path):
    result = DomainStore(tmp_path / "specimen.db")
    create_domain(result)
    result.semantic._save_web_pages("tools", revision(result), documents())
    stage(result)
    return result


def test_specimens_replay_proposals_revisions_and_export(store):
    tools = domain_tools(store)
    rev = revision(store)
    old_proposal = tools["preview_domain_ontology"](**SCOPE, expected_revision=rev, model=model())
    assert old_proposal["specimen_validation"]["status"] == "untested"
    old_rev = tools["apply_domain_ontology"](
        **SCOPE, expected_revision=rev, proposal_id=old_proposal["proposal_id"]
    )["analysis_revision"]
    broken = [{**CASES[0], "expected": "absent"}, *CASES[1:]]
    preview = tools["preview_domain_ontology"](
        **SCOPE, expected_revision=old_rev, model={**model(), "specimen_cases": broken}
    )
    assert preview["specimen_validation"]["status"] == "failed"
    proposal = dict(expected_revision=old_rev, proposal_id=preview["proposal_id"])
    inspect = tools["read_domain_ontology"]
    results = inspect(
        **SCOPE, view="specimen_validation", proposal_id=proposal["proposal_id"], subject_id="alpha"
    )
    assert results["total"] == 1 and results["rows"][0]["actual"] == "present"
    assert results["analysis_revision"] is None and results["review_state"] == "proposed"
    with pytest.raises(ValueError, match="Specimen validation failed"):
        tools["apply_domain_ontology"](**SCOPE, **proposal)
    assert revision(store) == old_rev
    verified = tools["preview_domain_ontology"](
        **SCOPE, expected_revision=old_rev, model={**model(), "specimen_cases": CASES}
    )
    assert verified["proposal_id"] != proposal["proposal_id"]
    checkpoint = dict(expected_revision=old_rev, proposal_id=verified["proposal_id"])
    result = tools["apply_domain_ontology"](**SCOPE, **checkpoint)
    assert result["specimen_validation"]["status"] == "passed"
    assert tools["apply_domain_ontology"](**SCOPE, **checkpoint)["already_applied"]
    revision_with_cases = result["analysis_revision"]
    full = inspect(**SCOPE, view="specimen_validation", revision=revision_with_cases, limit=1)
    assert full["total"] == 3 and full["next_offset"] == 1
    prior = inspect(**SCOPE, view="specimen_validation", revision=old_rev)
    assert prior["total"] == 0 and prior["specimen_validation"]["status"] == "untested"
    with pytest.raises(ValueError):
        inspect(**SCOPE, view="specimen_validation", subject_id="other")
    raw = build_ontology_bundle(store, "tools", TOPIC, revision_with_cases)
    with ZipFile(BytesIO(raw)) as archive:
        report = json.loads(archive.read("specimen-validation.json"))
        assert report["analysis_revision"] == revision_with_cases and report["status"] == "passed"
        assert (
            report["rows"]
            == inspect(**SCOPE, view="specimen_validation", revision=revision_with_cases)["rows"]
        )
        assert json.loads(archive.read("domain-model.json"))["specimen_cases"] == CASES
    preserved = tools["preview_domain_ontology"](
        **SCOPE, expected_revision=revision_with_cases, model=model()
    )
    assert preserved["specimen_validation"]["status"] == "passed"
    removed = tools["preview_domain_ontology"](
        **SCOPE, expected_revision=revision_with_cases, model={**model(), "specimen_cases": []}
    )
    assert (
        removed["specimen_validation"]["status"] == "untested"
        and removed["proposal_id"] != preserved["proposal_id"]
    )


def test_alignment_header_cases_pin_the_proposal(store):
    rev = revision(store)
    shared = (store, "tools", TOPIC, rev)
    details = model()
    part = {key: details.pop(key) for key in ("concepts", "mappings", "relations")}
    header = {**details, "specimen_cases": CASES}
    legacy = ontology.stage_ontology_alignment(*shared, "whole", {"header": details, **part})
    assert (
        "specimen_cases"
        not in ontology.read_domain_ontology(store, "tools", TOPIC, view="alignment_part", part_id="whole")[
            "part"
        ]["header"]
    )
    assert ontology.stage_ontology_alignment(*shared, "whole", {"header": details, **part})["unchanged"]
    staged = ontology.stage_ontology_alignment(*shared, "whole", {"header": header, **part}, legacy["digest"])
    proposal = ontology.preview_domain_ontology(*shared)
    assert proposal["specimen_validation"]["status"] == "passed"
    different = {**header, "specimen_cases": [{**CASES[0], "expected": "absent"}]}
    ontology.stage_ontology_alignment(*shared, "whole", {"header": different, **part}, staged["digest"])
    with pytest.raises(ValueError, match="changed after preview"):
        ontology.apply_domain_ontology(*shared, proposal["proposal_id"])
    assert ontology.preview_domain_ontology(*shared)["specimen_validation"]["status"] == "failed"
