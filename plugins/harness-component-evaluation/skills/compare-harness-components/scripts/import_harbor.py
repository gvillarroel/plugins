#!/usr/bin/env python3
"""Bind two single-job Harbor reports to a frozen component comparison."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from datetime import datetime
from pathlib import Path

from compare_components import ARMS, index_results, number, read_json, require, verify_schedule


def decode(raw):
    return read_json(raw.decode("utf-8-sig"))


def identifier(value):
    require(isinstance(value, str) and value and value == value.strip()
            and value.isprintable() and value.casefold() != "unknown",
            "Missing or unknown Harbor identifier.")
    return value


def usage(trial):
    tokens = trial["tokens"]
    inp, out, cached, total = (tokens[key] for key in ("input", "output", "cachedInput", "total"))
    for value in (inp, out, cached, total):
        require(value is None or (type(value) is int and value >= 0), "Invalid token count.")
    require(inp is None or cached is None or cached <= inp, "Cached input exceeds input.")
    expected = None if inp is None or out is None else inp + out
    require(total == expected, "Inconsistent token total. Cache is already included in input.")
    cost, latency = trial["costUsd"], trial["agentLatencyMs"]
    for value in (cost, latency):
        if value is not None:
            number(value)
    return {"cost_usd": cost, "latency_s": None if latency is None else latency / 1000, "tokens": total}


def check_summary(summary, trials, passed):
    """Cross-check the native rate and metric coverage against individual observations."""
    require(number(summary["passRate"], 0, 1) == passed / len(trials),
            "Harbor pass rate disagrees with trials.")
    for field in ("reward", "costUsd", "agentLatencyMs", "totalTokens"):
        values = [t["tokens"]["total"] if field == "totalTokens" else t[field] for t in trials]
        measured = [float(number(v, -math.inf)) for v in values if v is not None]
        metric = summary[field]
        if not measured:
            require(metric is None, "Harbor summary reports unmeasured usage.")
            continue
        require(isinstance(metric, dict) and type(metric["count"]) is int
                and metric["count"] == len(measured), "Harbor metric coverage disagrees with trials.")
        for name, expected in (("total", sum(measured)), ("average", statistics.fmean(measured)),
                               ("stddev", statistics.pstdev(measured)),
                               ("minimum", min(measured)), ("maximum", max(measured))):
            require(math.isclose(number(metric[name], -math.inf), expected, rel_tol=1e-12),
                    "Harbor metric summary disagrees with trials.")


def inspect_report(report, plan, arm):
    """Check the measured settings, including the one axis allowed to differ."""
    controls = plan["controls"]
    require(type(report["schemaVersion"]) is int and report["schemaVersion"] == 1
            and report["source"] == "harbor" and isinstance(report["jobs"], list)
            and len(report["jobs"]) == 1, "Expected one Harbor job in a schema v1 report per arm.")
    key = identifier(controls["reward_key"])
    threshold = number(controls["pass_threshold"], -math.inf)
    require(report["rewardKey"] == key and number(report["passThreshold"], -math.inf) == threshold,
            "Reward key or threshold differs from the plan.")
    job = report["jobs"][0]
    trials = job["trials"]
    require(job["complete"] is True and job["completenessProblems"] == [] and job["finishedAt"]
            and isinstance(trials, list) and trials, "Incomplete Harbor job.")
    try:
        require(datetime.fromisoformat(job["startedAt"]) <= datetime.fromisoformat(job["finishedAt"]),
                "Reversed Harbor job timestamps.")
    except (TypeError, ValueError):
        raise ValueError("Invalid Harbor job timestamps.") from None
    harness = plan[arm]["value"] if plan["kind"] == "harness" else controls["harness"]
    model = plan[arm]["value"] if plan["kind"] == "model" else controls["model"]
    passed = 0
    for trial in trials:
        actual = f"{identifier(trial['agent'])}@{identifier(trial['agentVersion'])}"
        require(actual == harness and identifier(trial["model"]) == model,
                "Observed harness or model differs from the plan.")
        require(trial["error"] is None, "Execution error. Resolve it under the recovery policy first.")
        reward = number(trial["reward"], -math.inf)
        require(number(trial["rewards"][key], -math.inf) == reward and trial["passed"] is (reward >= threshold),
                "Inconsistent reward or pass flag.")
        passed += trial["passed"]
    counts = {"requestedTrials": len(trials), "completedTrials": len(trials),
              "passedTrials": passed, "verifierFailedTrials": len(trials) - passed, "erroredTrials": 0}
    for field, expected in counts.items():
        count = job["summary"][field]
        require(type(count) is int and count == expected, "Harbor summary disagrees with trials.")
    check_summary(job["summary"], trials, passed)
    return job


def task_checksum(trial):
    return identifier(trial["taskChecksum"]).lower().removeprefix("sha256:")


def fixed_skill_signature(job):
    """Compare observed skill names per task and lock digests across harness/model arms."""
    provenance = job.get("skillProvenance")
    require(isinstance(provenance, list), "Missing Harbor skill provenance.")
    inventory = set()
    for entry in provenance:
        digest = entry["digest"]
        inventory.add((identifier(entry["name"]), None if digest is None else identifier(digest)))
    tasks = {}
    for trial in job["trials"]:
        skills = trial.get("skills")
        require(isinstance(skills, list), "Missing Harbor trial skills.")
        names = tuple(sorted(identifier(name) for name in skills))
        checksum = task_checksum(trial)
        require(tasks.setdefault(checksum, names) == names, "Harbor skills differ across repeats.")
    return inventory, tasks


def prepare(schedule, reports):
    """Return a private review template and measurements keyed by trial ID, never by order."""
    plan = schedule["plan"]
    by_checksum = {case["checksum"]: case["id"] for case in plan["cases"]}
    require(len(by_checksum) == len(plan["cases"]), "Each Harbor case needs a distinct task checksum.")
    review = {"digest": schedule["digest"], "reviewed_controls": False, "trials": []}
    measurements, task_names, versions = {}, {}, set()
    fixed_skills = None
    for arm in ARMS:
        raw = reports[arm]
        report = decode(raw)
        job = inspect_report(report, plan, arm)
        if plan["kind"] in ("model", "harness"):
            observed = fixed_skill_signature(job)
            require(fixed_skills is None or observed == fixed_skills, "Harbor skills differ across arms.")
            fixed_skills = observed
        versions.add((identifier(report["harborVersion"]), identifier(job["harborVersion"])))
        review[arm] = {"value": plan[arm]["value"], "job_id": identifier(job["jobId"]),
                       "report_sha256": hashlib.sha256(raw).hexdigest()}
        counts = Counter()
        for trial in job["trials"]:
            tid = identifier(trial["id"])
            require(tid not in measurements, "Reused trial ID.")
            checksum = task_checksum(trial)
            require(checksum in by_checksum, "Task checksum differs from the plan.")
            case = by_checksum[checksum]
            name = identifier(trial["taskName"])
            require(task_names.setdefault(case, name) == name, "Task name drift across trials.")
            counts[case] += 1
            review["trials"].append({
                "trial_id": tid, "arm": arm, "case": case,
                "repeat": 1 if plan["repeats"] == 1 else None, "critical": None,
                "checks": {check["id"]: None for check in plan.get("checks", [])},
            })
            measurements[tid] = {"passed": trial["passed"], **usage(trial)}
        require(counts == {case: plan["repeats"] for case in by_checksum.values()},
                "Unexpected trial coverage or repeat counts.")
    require(len(versions) == 1, "Harbor version drift.")
    require(review["baseline"]["job_id"] != review["candidate"]["job_id"], "Reused job ID.")
    return review, measurements


def convert(schedule, reports, review):
    template, measurements = prepare(schedule, reports)
    require(review["reviewed_controls"] is True, "Review the actual locks, treatments and controls.")
    for field in ("digest", *ARMS):
        require(review[field] == template[field], "Schedule or reviewed report changed.")
    expected = {item["trial_id"]: item for item in template["trials"]}
    rows = {}
    for entry in review["trials"]:
        tid = entry["trial_id"]
        binding = expected.pop(tid, None)
        require(binding and entry["arm"] == binding["arm"] and entry["case"] == binding["case"],
                "Duplicate, missing or mismatched trial ID.")
        repeat = entry["repeat"]
        require(type(repeat) is int and 1 <= repeat <= schedule["plan"]["repeats"],
                "Bind each repeat explicitly from the launch record.")
        key = (entry["arm"], entry["case"], repeat)
        require(key not in rows, "Duplicate scheduled repeat.")
        checks = entry["checks"]
        require(type(entry["critical"]) is bool and isinstance(checks, dict)
                and checks.keys() == binding["checks"].keys()
                and all(type(value) is bool for value in checks.values()),
                "Review the critical flag and every planned check.")
        rows[key] = dict(measurements[tid], critical=entry["critical"], checks=checks)
    require(not expected, "Review must cover every trial.")
    observations = [{**run, **rows[run["arm"], run["case"], run["repeat"]]} for run in schedule["runs"]]
    index_results(schedule, observations)
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    for arm in ARMS:
        parser.add_argument(arm, type=Path, help="Single-job final-report.json")
    parser.add_argument("mapping", type=Path, nargs="?", help="Completed review JSON")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template", type=Path, help="Create a private review template")
    mode.add_argument("--output", type=Path, help="Create private results.jsonl")
    args = parser.parse_args()
    if bool(args.mapping) != bool(args.output):
        parser.error("Pass a completed mapping only with --output.")
    try:
        schedule = decode(args.schedule.read_bytes())
        verify_schedule(schedule)
        reports = {arm: getattr(args, arm).read_bytes() for arm in ARMS}
        if args.template:
            template, _ = prepare(schedule, reports)
            payload = json.dumps(template, indent=2, allow_nan=False) + "\n"
        else:
            rows = convert(schedule, reports, decode(args.mapping.read_bytes()))
            payload = "".join(json.dumps(row, allow_nan=False) + "\n" for row in rows)
        with (args.template or args.output).open("x", encoding="utf-8", newline="\n") as target:
            target.write(payload)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    except (KeyError, TypeError, OverflowError):
        parser.error("Malformed input. Check the schedule, Harbor reports and review schema.")


if __name__ == "__main__":
    main()
