from copy import deepcopy

import pytest

from knowledge_catalog import domain_report_validation as report


def topic():
    c = {"source_id": "manual", "locator": "Harbor · 3", "quote": "The west pier serves the ferry.", "sha256": "b"*64}
    sources = {"manual": (1, {"id": "manual", "domain_id": "ports", "document": {"sha256": c["sha256"]}})}
    study = {"topic_id": "piers", "domain_id": "ports", "model": {"questions": ["Where does the ferry dock?"]},
             "sources": [{"source_id": "manual", "sha256": c["sha256"], "concepts": [c], "relations": [], "observations": []}]}
    note = {"scope_sha256": report._scope_digest(study), "answers": {"Where does the ferry dock?": {
        "answer": "At the west pier.", "witnesses": [c]}}}
    return study, sources, note, c


def test_topic_question_requires_the_reviewed_corpus_and_its_exact_passage():
    study, sources, profile, _ = topic()

    def answer():
        result, = report._topic_questions(study, profile, sources, "ports")
        return result

    assert answer()[1] == ["At the west pier."]
    for mutation in ("new_source", "relabel", "moved_passage", "reassign_subject", "changed_observation", "unpublished_capture"):
        before = deepcopy(study)
        if mutation == "new_source":
            study["sources"].append({**study["sources"][0], "source_id": "other"})
        elif mutation == "relabel":
            study["model"]["mappings"] = [{"match": "distinct"}]
        elif mutation == "moved_passage":
            study["sources"][0]["concepts"] = [{**study["sources"][0]["concepts"][0], "locator": "Harbor · 4"}]
        elif mutation == "reassign_subject":
            study["subjects"] = [{"id": "other", "label": "Another carrier"}]
        elif mutation == "changed_observation":
            study["sources"][0]["observations"] = [{"subject_id": "other", "state": "absent", "qualifier": "Winter"}]
        else:
            study["corpus_changed"] = True
        assert answer()[1][0].startswith("Pending.") and answer()[2] == []
        study = before
    sources["manual"][1]["domain_id"] = "other"
    assert answer()[2] == []


def test_topic_can_reuse_one_matching_glossary_claim_only_within_its_own_source_set():
    study, sources, _, c = topic()
    answer = ("Where does the ferry dock?", ["The west pier."], [c])
    def rows(glossary):
        return list(report._topic_questions(study, {}, sources, "ports", glossary))
    assert rows([answer]) == [answer]
    assert not rows([answer, answer])[0][2]
    assert not rows([(answer[0], answer[1], [{**c, "source_id": "a-different-topic"}])])[0][2]
    assert not rows([(answer[0], answer[1], [{**c, "sha256": "a"*64}])])[0][2]


def test_additions_outside_the_study_preserve_an_answer_with_unchanged_support():
    study, sources, profile, _ = topic()
    study.update(corpus_changed=True, corpus_changes=[{"source_id": "draft", "change": "added"}])
    def resolved():
        return next(report._topic_questions(study, profile, sources, "ports"))[2]
    assert resolved()
    sources["draft"] = (2, {"id": "draft", "domain_id": "ports"})
    assert resolved()
    study["corpus_changes"] = [{"source_id": "manual", "change": "added"}]
    assert not resolved()
    del sources["draft"]
    for action in ("changed", "removed"):
        study["corpus_changes"] = [{"source_id": "manual", "change": action}]
        assert not resolved()


def test_glossary_questions_keep_independent_witnesses_and_reject_wrong_claims():
    _, sources, _, proof = topic()
    entry = {"id": "pier", "domain_id": "ports", "definition_sha256": "v", "supporting_passages": []}
    witness = dict(proof, domain_id="ports", term_id="pier", definition_sha256="v", claim_id="usage",
                   question="Where does the ferry dock?", version_status="current")
    alternate = {**witness, "source_id": "map", "quote": "West pier, berth 2."}
    sources["map"] = (2, {**sources["manual"][1], "id": "map"})
    entry["supporting_passages"] = [witness, alternate]
    snapshot = {"glossary_evidence": {"pier": entry}}
    profile = {"pier/usage": {"question": witness["question"], "definition_sha256": "v", "witnesses": [witness],
                              "answer": "Reviewed only for one witness."}}
    row, = report._glossary_questions(snapshot, profile, sources, "ports")
    assert row[1] == ["“The west pier serves the ferry.”", "“West pier, berth 2.”"]
    assert row[2] == [witness, alternate]
    alternate["version_status"] = "archived"
    row, = report._glossary_questions(snapshot, profile, sources, "ports")
    assert row[1] == ["Reviewed only for one witness."] and row[2] == [witness]
    witness["version_status"] = "archived"
    row, = report._glossary_questions(snapshot, profile, sources, "ports")
    assert row[1][0].startswith("Pending.") and row[2] == []
    witness["term_id"] = "unrelated"
    with pytest.raises(ValueError, match="different term"):
        list(report._glossary_questions(snapshot, profile, sources, "ports"))
