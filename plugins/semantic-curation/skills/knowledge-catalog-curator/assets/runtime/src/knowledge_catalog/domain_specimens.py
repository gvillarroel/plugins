"""Evaluate curator-authored specimen expectations against a single pinned ontology analysis."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
EvidenceState = Literal["present", "absent", "conditional", "conflict", "unknown"]


class SpecimenScope(BaseModel):
    """Select a captured source, a term in that source, or an exact observation qualifier."""

    model_config = ConfigDict(strict=True, extra="forbid")
    source_id: Identifier | None = None
    local_id: Identifier | None = None
    qualifier: Annotated[str, Field(max_length=4096)] | None = None

    @model_validator(mode="after")
    def check_scope(self):
        if self.local_id is not None and self.source_id is None:
            raise ValueError("A source-local term requires its source_id.")
        if self.source_id is None and self.qualifier is None:
            raise ValueError("Select a source or an exact qualifier, or omit scope.")
        return self


class SpecimenCase(BaseModel):
    """A stable expected result specified independently of the observations under test."""

    model_config = ConfigDict(strict=True, extra="forbid")
    id: Identifier
    subject_id: Identifier
    concept_id: Identifier
    expected: EvidenceState
    scope: SpecimenScope | None = None
    rationale: Annotated[str, Field(min_length=1, max_length=4096)] | None = None


_CASES = TypeAdapter(list[SpecimenCase])


def _scope_error(case, sources, mapped_terms):
    """An unresolvable reference must never pass a check expecting an unknown state."""
    scope = case.scope
    if scope is None:
        return None
    selected = sources.values()
    if scope.source_id is not None:
        source = sources.get(scope.source_id)
        if source is None:
            return "The selected source is outside this analysis."
        if source["status"] not in {"analyzed", "no_evidence"} or not source["sha256"]:
            return "The selected source has no assessed document in this analysis."
        if scope.local_id is not None:
            if not any(term["id"] == scope.local_id for term in source["concepts"]):
                return "The selected term does not exist in this source version."
            if (scope.source_id, scope.local_id, case.concept_id) not in mapped_terms:
                return "The selected term has no reviewed mapping to this canonical concept."
        selected = (source,)
    if scope.qualifier is not None and not any(
        obs["subject_id"] == case.subject_id
        and (scope.local_id is None or obs["local_id"] == scope.local_id)
        and obs["qualifier"] == scope.qualifier
        for source in selected
        for obs in source["observations"]
    ):
        return "The exact qualifier does not identify an observed scope for this specimen."
    return None


def validate_specimens(bundle, cases):
    """Replay a suite on an applied or proposed bundle. Unknown is an evidence state; misses are unresolved."""
    # The domain ontology input schema can embed SpecimenCase; import its evidence rules at call time.
    from .domain_ontology import _evidence_state, _pattern_detail

    cases = _CASES.validate_python(cases, strict=True)
    if len({c.id for c in cases}) != len(cases):
        raise ValueError("Each specimen case needs a unique ID.")
    subjects = {s["id"]: s["label"] for s in bundle["subjects"]}
    concepts = {c["id"]: c["label"] for c in bundle["model"]["concepts"]}
    mapped_terms = {(m["source_id"], m["local_id"], m["canonical_id"]) for m in bundle["model"]["mappings"]}
    sources = {s["source_id"]: s for s in bundle["sources"]}
    observed_by_concept = {}
    tested_subjects = set()
    tested_concepts = set()
    counts = {"pass": 0, "fail": 0, "unresolved": 0}
    rows = []
    for case in cases:
        reason = None
        if case.subject_id not in subjects:
            reason = "The comparison subject does not exist in this analysis."
        elif case.concept_id not in concepts:
            reason = "The canonical concept does not exist in this analysis."
        else:
            reason = _scope_error(case, sources, mapped_terms)
        row = case.model_dump(exclude_none=True)
        row.update(subject_label=subjects.get(case.subject_id), concept_label=concepts.get(case.concept_id))
        if reason:
            row.update(actual=None, evidence=[], status="unresolved", reason=reason)
        else:
            if case.concept_id not in observed_by_concept:
                detail = _pattern_detail(bundle, case.concept_id)
                observed_by_concept[case.concept_id] = {
                    cell["subject_id"]: cell["observations"] for cell in detail["cells"]
                }
            evidence = observed_by_concept[case.concept_id][case.subject_id]
            if case.scope is not None:
                selected = case.scope.model_dump(exclude_none=True)
                evidence = [o for o in evidence if all(o[key] == value for key, value in selected.items())]
            actual = _evidence_state(evidence)
            row.update(actual=actual, evidence=evidence, status="pass" if case.expected == actual else "fail")
            tested_subjects.add(case.subject_id)
            tested_concepts.add(case.concept_id)
        rows.append(row)
        counts[row["status"]] += 1

    passed = counts["pass"] == len(cases) if cases else None
    return {
        "domain_id": bundle["domain_id"],
        "topic_id": bundle["topic_id"],
        "analysis_revision": bundle["analysis_revision"],
        "status": "untested" if not cases else "passed" if passed else "failed",
        "passed": passed,
        "total": len(rows),
        "counts": counts,
        "coverage": {
            "subjects_tested": len(tested_subjects),
            "subjects_total": len(subjects),
            "concepts_tested": len(tested_concepts),
            "concepts_total": len(concepts),
            "untested_subject_ids": sorted(subjects.keys() - tested_subjects),
        },
        "rows": rows,
    }
