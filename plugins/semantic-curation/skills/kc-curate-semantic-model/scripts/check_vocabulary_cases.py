"""Replay scoped classification and glossary questions against a Knowledge Catalog inventory."""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path


def label(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def glossary_forms(title):
    """Index a registered label and its explicit initialism when both spellings agree."""
    forms = {label(title)}
    normalized = unicodedata.normalize("NFKC", title).strip()
    pair = re.fullmatch(r"([^()]+?)\s+\(([A-Z][A-Z0-9]{1,9})\)", normalized)
    if pair:
        name, initials = pair.groups()
        words = re.findall(r"[^\W_]+", name)
        if "".join(word[0] for word in words).upper() == initials:
            forms.update((label(name), label(initials)))
    return forms


def expected_terms(value):
    if isinstance(value, str) and value.strip():
        return [value]
    if (
        isinstance(value, list)
        and all(isinstance(term, str) and term.strip() for term in value)
        and len(set(value)) == len(value)
    ):
        return sorted(value)
    raise ValueError(
        "A glossary expectation must be a term ID or a list of distinct term IDs."
    )


def expected_axis(value):
    if value == {"disposition": "outside_axis"}:
        return "outside_axis", []
    if isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value) and len(set(value)) == len(value):
        return ("classified" if value else "unknown"), sorted(value)
    raise ValueError("An axis expectation needs distinct value IDs, [] for unknown, or an outside_axis disposition.")


def case_scope(record):
    basis = record.get("basis", "documented_behavior")
    if basis not in {
        "documented_behavior",
        "documented_option",
        "observed_configuration",
    }:
        raise ValueError(
            "Choose a documented behavior, documented option or observed configuration."
        )
    instance = record.get("instance_id")
    if instance is not None and (
        basis != "observed_configuration"
        or not isinstance(instance, str)
        or not instance.strip()
    ):
        raise ValueError("An instance ID identifies an observed configuration.")
    operation = record.get("operation_id")
    if operation is not None and (
        not isinstance(operation, str) or not operation.strip()
    ):
        raise ValueError("Give an identified operation a nonempty operation_id.")
    return attribution_scope(record) + (basis, instance, operation)


def operation_key(scope, axis):
    subject, surface, _, _, _, basis, instance, operation = scope
    return subject, surface, basis, instance, operation, axis


def attribution_scope(row):
    return tuple(
        row[k] for k in ("subject_id", "surface", "source_id", "sha256", "locator")
    )


def names_subject(quote, subject):
    name = subject.get("label") or subject["id"]
    return bool(
        re.search(r"(?<!\w)" + re.escape(label(name)) + r"(?!\w)", label(quote))
    )


def reviewed_attributions(
    rows, domain_id, topic_id, subjects, sources, passages, positions
):
    """Index curator-reviewed specimen and surface names beside their cited passage."""
    attributions = defaultdict(set)
    issues = []
    for row in rows:
        subject, surface, sid, sha, case_locator = attribution_scope(row)
        anchor = row["anchor_locator"]
        claim = (sid, sha, case_locator)
        support = (sid, sha, anchor)
        same_section = case_locator == anchor or (
            " · " in case_locator
            and " · " in anchor
            and case_locator.rsplit(" · ", 1)[0] == anchor.rsplit(" · ", 1)[0]
        )
        if (
            subject in subjects
            and sources.get(sid, {}).get("sha256") == sha
            and claim in positions
            and support in positions
            and same_section
            and abs(positions[claim] - positions[support]) <= 1
            and row.get("quote")
            and row["quote"] in passages[support]
            and names_subject(row["quote"], subjects[subject])
            and isinstance(row.get("rationale"), str)
            and row["rationale"].strip()
            and row.get("domain_id", domain_id) == domain_id
            and row.get("topic_id", topic_id) == topic_id
        ):
            attributions[claim].add((subject, surface))
        else:
            issues.append(
                {
                    "kind": "invalid_subject_attribution",
                    "subject_id": subject,
                    "source_id": sid,
                    "locator": case_locator,
                }
            )
    return attributions, issues


def check_topic_scope(snapshot, topic_id, judgments, suite, passages, positions):
    domain = snapshot["domain"]
    bindings = [
        value
        for value in [topic_id, suite.get("topic_id"), judgments.get("topic_id")]
        if value is not None
    ]
    if not bindings:
        rejected, issues = {}, []
        for group, rows in (("cases", suite["cases"]), ("judgments", judgments["observations"])):
            rejected[group] = set()
            for index, row in enumerate(rows):
                if row.get("domain_id", domain["id"]) != domain["id"] or row.get("topic_id") is not None:
                    rejected[group].add(index)
                    issues.append({"kind":"invalid_domain_scope", "collection":group, "index":index})
        return {"mode": "domain_only", "topic_id": None}, issues, rejected["cases"], rejected["judgments"]
    if any(not isinstance(value, str) or not value.strip() for value in bindings):
        raise ValueError("Supply a nonempty topic ID.")
    topic_id = bindings[0]
    if suite.get("topic_id") != topic_id or judgments.get("topic_id") != topic_id:
        raise ValueError(
            "Both the cases and judgments must identify the selected topic."
        )
    model = snapshot.get("ontology_models", {}).get(topic_id)
    if not model or (model.get("domain_id"), model.get("topic_id")) != (
        domain["id"],
        topic_id,
    ):
        raise ValueError("The selected topic does not belong to this domain snapshot.")
    if any(
        group.get("analysis_revision", model["analysis_revision"])
        != model["analysis_revision"]
        for group in (judgments, suite)
    ):
        raise ValueError(
            "The requested analysis revision differs from the topic snapshot."
        )

    subjects = {s["id"]: s for s in model["subjects"]}
    sources = {
        s["source_id"]: s
        for s in model["sources"]
        if s.get("sha256") and s["status"] == "analyzed"
    }
    rejected_cases, rejected_judgments = set(), set()
    attributions, issues = reviewed_attributions(
        judgments.get("subject_attributions", []),
        domain["id"],
        topic_id,
        subjects,
        sources,
        passages,
        positions,
    )
    seen = defaultdict(Counter)
    case_sources, without_observation = set(), set()
    for rows, collection, rejected in [
        (judgments["observations"], "judgments", rejected_judgments),
        (suite["cases"], "cases", rejected_cases),
    ]:
        for index, row in enumerate(rows):
            subject, source = row["subject_id"], row["source_id"]
            pin = sources.get(source)
            observations = (pin or {}).get("observations", [])
            source_subjects = {o["subject_id"] for o in observations}
            prior = source_subjects == {subject} or any(
                o["subject_id"] == subject and o.get("locator") == row["locator"]
                for o in observations
            )
            attributed = attributions.get((source, row["sha256"], row["locator"]))
            checks = {
                "row_domain": row.get("domain_id", domain["id"]) == domain["id"],
                "row_topic": row.get("topic_id", topic_id) == topic_id,
                "registered_subject": subject in subjects,
                "matches_topic_source_pin": bool(
                    pin and pin["sha256"] == row["sha256"]
                ),
                "subject_attributed_to_source": (subject, row["surface"]) in attributed
                if attributed
                else prior,
            }
            if not all(checks.values()):
                issues.append(
                    {
                        "kind": "invalid_topic_scope",
                        "collection": collection,
                        "index": index,
                        "subject_id": subject,
                        "source_id": source,
                        "checks": checks,
                    }
                )
                rejected.add(index)
                continue
            if collection == "cases":
                case_sources.add(source)
                seen[subject]["scenarios"] += 1
                for expected in row.get("axes", {}).values():
                    status, _ = expected_axis(expected)
                    key = {"classified":"positive_answers", "unknown":"unknown_answers", "outside_axis":"outside_axis_answers"}[status]
                    seen[subject][key] += 1
                seen[subject]["glossary_questions"] += len(row.get("glossary", {}))
            else:
                seen[subject]["reviewed_judgments"] += 1
            if not any(o["subject_id"] == subject for o in pin.get("observations", [])):
                without_observation.add((subject, source))
    fields = (
        "scenarios",
        "positive_answers",
        "unknown_answers",
        "outside_axis_answers",
        "glossary_questions",
        "reviewed_judgments",
    )
    coverage = {s: {k: seen[s][k] for k in fields} for s in sorted(subjects)}
    return (
        {
            "mode": "topic",
            "topic_id": topic_id,
            "domain_revision": domain["revision"],
            "analysis_revision": model["analysis_revision"],
            "subjects_in_topic": len(subjects),
            "subjects_with_cases": sum(bool(v["scenarios"]) for v in coverage.values()),
            "subjects_with_positive_answers": sum(
                bool(v["positive_answers"]) for v in coverage.values()
            ),
            "subjects_without_cases": [
                s for s in coverage if not coverage[s]["scenarios"]
            ],
            "subject_coverage": coverage,
            "analyzed_topic_sources": len(sources),
            "distinct_case_sources": len(case_sources),
            "case_source_ids": sorted(case_sources),
            "pairs_without_prior_source_observation": sorted(without_observation),
            "reviewed_subject_attributions": sum(map(len, attributions.values())),
        },
        issues,
        rejected_cases,
        rejected_judgments,
    )


def check(snapshot, documents, judgments, suite, topic_id=None):
    """Treat unjudged axes as unknown. A human interprets the passages before replay."""
    domain = snapshot["domain"]
    if judgments["domain_id"] != domain["id"] or suite["domain_id"] != domain["id"]:
        raise ValueError(
            "The inventory, judgments and questions must identify the same domain."
        )
    items = {
        (i["kind"], i["id"]): i
        for i in snapshot["items"]
        if i["domain_id"] == domain["id"]
    }
    passages, positions, captured_documents = {}, {}, {}
    for doc in documents:
        if doc["domain_id"] != domain["id"]:
            continue
        key = doc["source_id"], doc["sha256"]
        if ("source", key[0]) not in items:
            continue
        text = "\n\n".join(p["text"] for p in doc["passages"])
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != key[1]:
            raise ValueError(f"Captured text differs from its hash for {key[0]}.")
        captured_documents[key] = doc
        for position, p in enumerate(doc["passages"]):
            locator = (*key, p["locator"])
            if locator in passages:
                raise ValueError(f"Duplicate passage locator for {key[0]}.")
            passages[locator] = p["text"]
            positions[locator] = position

    topic_scope, issues, rejected_cases, rejected_judgments = check_topic_scope(
        snapshot, topic_id, judgments, suite, passages, positions
    )

    def has_quote(evidence):
        return bool(
            evidence
            and evidence.get("quote")
            and evidence["quote"]
            in passages.get(
                (evidence["source_id"], evidence["sha256"], evidence["locator"]), ""
            )
        )

    def valid_axis(item):
        return bool(
            item
            and item.get("subtype") == suite["axis_subtype"]
            and not item.get("assessment")
            and has_quote(item.get("evidence"))
        )

    single_axes = judgments.get("one_value_per_operation", {})
    if not isinstance(single_axes, dict) or any(
        not isinstance(unit, str)
        or not unit.strip()
        or not valid_axis(items.get(("taxonomy", axis)))
        for axis, unit in single_axes.items()
    ):
        raise ValueError(
            "Each one_value_per_operation entry must name a verified axis and describe its unit."
        )
    classified = defaultdict(set)
    structured_values = defaultdict(set)
    row_checks = []

    def table_reference(record, role):
        from table_evidence import verify_table_row

        key = record["source_id"], record["sha256"]
        evidence = {
            **record,
            "quote": record.get("quote") or passages.get((*key, record["locator"]), ""),
        }
        state, reason = verify_table_row(captured_documents.get(key), evidence)
        check = {
            "role": role,
            "subject_id": record["subject_id"],
            "source_id": key[0],
            "sha256": key[1],
            "locator": record["locator"],
            "status": state,
            "reason": reason,
        }
        row_checks.append(check)
        if state != "verified":
            issues.append({"kind": "unverified_table_row", **check})
            return None
        return json.dumps(record["table_row"], sort_keys=True)

    operation_evidence = defaultdict(lambda: defaultdict(list))
    outside = defaultdict(list)
    applicability = defaultdict(lambda: defaultdict(list))

    def applicability_key(scope, axis, table_key):
        if scope[-1] is not None:
            return ("operation", *operation_key(scope, axis))
        return ("passage", scope, axis, table_key)

    for index, finding in enumerate(judgments["observations"]):
        if index in rejected_judgments:
            continue
        scope = case_scope(finding)
        if not has_quote(finding):
            issues.append(
                {
                    "kind": "unverified_judgment",
                    "scope": scope,
                    "axis": finding["axis_id"],
                }
            )
            continue
        table_key = None
        if "table_row" in finding:
            table_key = table_reference(finding, "judgment")
            if table_key is None:
                continue
        if finding.get("basis") == "observed_configuration":
            instance = finding.get("instance_id")
            if not instance or not re.search(
                r"(?<!\w)" + re.escape(instance) + r"(?!\w)", finding["quote"]
            ):
                issues.append(
                    {
                        "kind": "missing_instance_evidence",
                        "scope": scope,
                        "axis": finding["axis_id"],
                    }
                )
                continue
        axis = finding["axis_id"]
        parent = items.get(("taxonomy", axis), {})
        citation = {k: finding[k] for k in ("source_id", "sha256", "locator", "quote")}
        decision = applicability_key(scope, axis, table_key)
        if "disposition" in finding:
            if (finding["disposition"] != "outside_axis" or "value_id" in finding or not valid_axis(parent)
                    or not isinstance(finding.get("rationale"), str) or not finding["rationale"].strip()):
                issues.append({"kind": "invalid_axis_disposition", "scope": scope, "axis": axis})
                continue
            proof = {**citation, "rationale": finding["rationale"]}
            outside[scope, axis].append((table_key, proof))
            applicability[decision]["outside_axis"].append(proof)
            continue
        value = finding["value_id"]
        child = items.get(("taxonomy", value), {})
        ev = child.get("evidence") or {}
        if (
            not valid_axis(parent)
            or child.get("subtype") != suite["value_subtype"]
            or not has_quote(ev)
            or ev.get("relation") != "broader"
            or ev.get("target_id") != axis
            or child.get("assessment")
            or parent.get("assessment")
        ):
            issues.append(
                {"kind": "invalid_taxonomy_membership", "axis": axis, "value": value}
            )
            continue
        classified[scope, axis].add(value)
        applicability[decision]["classified"].append({**citation, "value_id": value})
        if table_key is not None:
            structured_values[scope, axis, table_key].add(value)
        if scope[-1] is not None and axis in single_axes:
            operation_evidence[operation_key(scope, axis)][value].append(citation)

    incompatible = {key for key, readings in applicability.items() if len(readings) > 1}
    for key in sorted(incompatible, key=repr):
        issues.append({"kind": "conflicting_axis_applicability", "scope": key, "evidence": applicability[key]})

    conflicts = {
        key: values for key, values in operation_evidence.items() if len(values) > 1
    }
    for (
        subject,
        surface,
        basis,
        instance,
        operation,
        axis,
    ), values in conflicts.items():
        issues.append(
            {
                "kind": "conflicting_values_for_operation",
                "subject_id": subject,
                "surface": surface,
                "basis": basis,
                "instance_id": instance,
                "operation_id": operation,
                "axis": axis,
                "unit": single_axes[axis],
                "value_evidence": dict(values),
            }
        )

    glossary = defaultdict(set)
    for (kind, key), item in items.items():
        if (
            kind == "glossary"
            and item.get("description", "").strip()
            and has_quote(item.get("evidence"))
        ):
            for form in glossary_forms(item["title"]):
                glossary[form].add(key)
    results = []
    case_ids = set()
    for index, case in enumerate(suite["cases"]):
        if case["id"] in case_ids:
            raise ValueError("Give each competency question a unique ID.")
        case_ids.add(case["id"])
        scope = case_scope(case)
        case_has_passage = scope[2:5] in passages
        if not case_has_passage:
            issues.append({"kind": "missing_case_passage", "id": case["id"]})
        case_in_scope = case_has_passage and index not in rejected_cases
        table_key = None
        if "table_row" in case:
            table_key = table_reference(case, "case")
            case_in_scope = case_in_scope and table_key is not None
        if not case.get("axes") and not case.get("glossary"):
            raise ValueError(f"Case {case['id']} must ask at least one question.")
        for axis, expected in case.get("axes", {}).items():
            existing = items.get(("taxonomy", axis))
            expected_status, expected_values = expected_axis(expected)
            values = sorted(
                structured_values[scope, axis, table_key]
                if "table_row" in case
                else classified[scope, axis]
            )
            exclusions = [proof for row, proof in outside[scope, axis] if table_key is None or row == table_key]
            if not case_in_scope or not valid_axis(existing):
                status = "unverified"
            elif ((values and exclusions) or applicability_key(scope, axis, table_key) in incompatible
                  or operation_key(scope, axis) in conflicts):
                status = "conflict"
            elif exclusions:
                status = "outside_axis"
            else:
                status = "classified" if values else "unknown"
            matches = bool(
                case_in_scope
                and valid_axis(existing)
                and status == expected_status
                and values == expected_values
            )
            results.append(
                {
                    "id": case["id"],
                    "axis": axis,
                    "basis": scope[5],
                    "instance_id": scope[6],
                    "operation_id": scope[7],
                    "expected": expected,
                    "observed": values,
                    "disposition": status,
                    **({"scope_evidence": exclusions} if exclusions else {}),
                    "passed": matches,
                }
            )
        for query, expected in case.get("glossary", {}).items():
            values = sorted(glossary[label(query)])
            resolution = (
                "unmatched"
                if not values
                else "unique"
                if len(values) == 1
                else "ambiguous"
            )
            results.append(
                {
                    "id": case["id"],
                    "term": query,
                    "expected": expected,
                    "observed": values,
                    "resolution": resolution,
                    "passed": values == expected_terms(expected) and case_in_scope,
                }
            )
    if not results:
        raise ValueError("The suite contains no competency questions.")
    failed = sum(not row["passed"] for row in results)
    return {
        "domain_id": domain["id"],
        "revision": domain["revision"],
        "scope": topic_scope,
        "cases": len(case_ids),
        "questions": len(results),
        "failed": failed,
        "issues": issues,
        **({"table_row_checks": row_checks} if row_checks else {}),
        "passed": failed == 0 and not issues,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "documents", "judgments", "cases"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument(
        "--topic",
        help="Validate the subject roster and document pins of this applied topic.",
    )
    args = parser.parse_args()
    try:
        report = check(
            *(
                json.loads(getattr(args, k).read_text(encoding="utf-8-sig"))
                for k in ("snapshot", "documents", "judgments", "cases")
            ),
            topic_id=args.topic,
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Could not evaluate vocabulary cases: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
