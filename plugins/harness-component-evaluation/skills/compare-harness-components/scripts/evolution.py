#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab>=4,<6"]
# ///
"""Compare two linked development rounds using their private, observed measurements."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import compare_components as cmp
from evolution_report import EvolutionBrief, aggregate
from paired_details import check_outcomes, development_cases


def _development(first, second):
    cmp.require(all(s["plan"]["split"] == "development" for s in (first, second)),
                "Evolution accepts development schedules only")


def _measure(schedule, indexed, evidence_digest):
    plan = schedule["plan"]
    counts = {arm: {} for arm in cmp.ARMS}
    paired = {"both": [], "baseline_only": [], "candidate_only": [], "neither": []}
    for case in development_cases(plan, indexed):
        paired[case["outcome"]].append(case["case"])
        for arm in cmp.ARMS:
            record = case[arm]
            counts[arm][case["case"]] = {
                "passes": record["passed"],
                "failed_attempts": record["failed_attempts"],
                "critical_attempts": record["critical_attempts"],
                "failed_checks": record["failed_checks"],
                "critical": len(record["critical_attempts"]),
                "check_misses": {c["id"]: len(record["failed_checks"].get(c["id"], ()))
                                 for c in plan["checks"]},
            }
    proof = {"schedule_digest": schedule["digest"],
             "evidence_digest": evidence_digest}
    return counts, paired, proof, check_outcomes(plan, indexed)


def _partition(before, after, repeats):
    """Partition cases by all-attempt success for one arm across two rounds."""
    groups = {"retained": [], "lost": [], "gained": [], "neither": []}
    for case, counts in before.items():
        reliable = after[case]["passes"] == repeats
        if counts["passes"] == repeats:
            label = "retained" if reliable else "lost"
        else:
            label = "gained" if reliable else "neither"
        groups[label].append(case)
    return groups


def compare_rounds(first, first_rows, change, second, second_rows):
    """Return descriptive transitions, with case identifiers, for private diagnosis only."""
    _development(first, second)
    expected, original, proof = cmp.prepare_iteration(first, first_rows, change)
    cmp.require(cmp.canonical(expected) == cmp.canonical(second),
                "Second schedule does not match the previous schedule, evidence and change")
    before, first_pairs, first_proof, first_checks = _measure(first, original, proof)
    del original
    rerun = cmp.index_results(second, second_rows)
    after, second_pairs, second_proof, second_checks = _measure(second, rerun, cmp.evidence_digest(rerun))
    plan = first["plan"]
    n, k = len(plan["cases"]), plan["repeats"]
    cases = {case["id"]: case for case in plan["cases"]}

    def trace(case, arm="candidate"):
        labels = {key: cases[case][key] for key in ("suite", "category") if key in cases[case]}
        return {"case": case, **labels, "before": before[arm][case], "after": after[arm][case]}

    transitions = {}
    for arm in cmp.ARMS:
        groups = _partition(before[arm], after[arm], k)
        changes = [trace(case, arm) for case in before[arm] if before[arm][case] != after[arm][case]]
        transitions[arm] = {
            "rate_change_pp": 100 * (len(groups["gained"]) - len(groups["lost"])) / n,
            "counts": {label: len(ids) for label, ids in groups.items()},
            "cases": groups,
            "changed_measurements": changes,
        }

    return {
        "split": "development", "kind": plan["kind"], "synthetic": plan["synthetic"],
        "cases": n, "attempts_per_case": k,
        "transitions": transitions,
        "paired": {"before": first_pairs, "after": second_pairs},
        "check_outcomes": {"before": first_checks, "after": second_checks},
        "focus": {field: trace(change[field]) for field in ("failure", "preserve")},
        "lineage": {"before": first_proof, "change_digest": cmp.digest(change), "after": second_proof},
        "aggregate": aggregate(plan, change["candidate"], before, after, transitions),
    }


def _save(data, out, report_dir):
    if report_dir is not None:
        from component_report import write_brief

        cmp.separate_report_dir(out, report_dir)
        cmp.require(not out.exists() and not out.is_symlink(), "Choose a fresh output path")
        report_dir.mkdir(parents=True, exist_ok=False)
        write_brief(EvolutionBrief(data["aggregate"]), report_dir)
    cmp.write_new(out, data)


def _demo(out):
    """Write a fixed synthetic study with offsetting changes on two different tasks."""
    plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
    cmp.require(plan["synthetic"] is True, "The example must remain synthetic")
    change = cmp.read_json((cmp.EXAMPLES / "change.json").read_bytes())
    first = cmp.make_schedule(plan)
    first_rows = list(cmp.demo_rows(first))
    second = cmp.next_round(first, first_rows, change)
    second_rows = list(cmp.demo_rows(second))
    for row in second_rows:
        if row["arm"] == "candidate" and row["case"] == change["failure"]:
            row.update(passed=True, checks=dict.fromkeys(row["checks"], True))
        if row["arm"] == "candidate" and row["case"] == "t02" and row["repeat"] == 1:
            row["passed"] = False
            row["checks"]["tool"] = False

    data = compare_rounds(first, first_rows, change, second, second_rows)
    out.mkdir(parents=True, exist_ok=False)
    for name, schedule, rows in (("first", first, first_rows), ("second", second, second_rows)):
        cmp.write_new(out / name / "schedule.json", schedule)
        with (out / name / "results.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
            for row in rows:
                stream.write(cmp.canonical(row) + "\n")
    cmp.write_new(out / "change.json", change)
    _save(data, out / "evolution.json", out / "report")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("compare", help="Write a private development comparison")
    for name in ("first_schedule", "first_results", "change", "second_schedule", "second_results"):
        compare.add_argument(name, type=Path)
    compare.add_argument("--report-dir", type=Path, help="New folder for aggregate Markdown and PDF")
    demo = commands.add_parser("demo", help="Write two synthetic rounds and their comparison")
    for cmd in (compare, demo):
        cmd.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "demo":
        _demo(args.out)
        return
    first = cmp.read_json(args.first_schedule.read_bytes())
    second = cmp.read_json(args.second_schedule.read_bytes())
    # Decline private splits before opening any measurements.
    _development(first, second)
    data = compare_rounds(first, cmp.read_rows(args.first_results), cmp.read_json(args.change.read_bytes()),
                          second, cmp.read_rows(args.second_results))
    _save(data, args.out, args.report_dir)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, ImportError) as exc:
        sys.exit(f"Evolution comparison stopped: {exc}")
