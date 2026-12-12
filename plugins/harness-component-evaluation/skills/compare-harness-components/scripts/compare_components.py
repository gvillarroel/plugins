#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab>=4,<6"]
# ///
"""Plan paired runs, assess observed results, and iterate on a single component."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import statistics
import sys
from pathlib import Path

ARMS = ("baseline", "candidate")
LIMITS = {"cost_usd": "max_cost_usd", "p95_s": "max_p95_s", "tokens": "max_tokens"}
SPLITS = ("development", "validation", "holdout")
EXAMPLES = Path(__file__).resolve().parents[1] / "assets" / "examples"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def read_json(raw):
    value = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(value, dict), "Expected a JSON object")
    return value


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def write_new(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def check_text(value, limit=256):
    require(isinstance(value, str) and value == value.strip() and 0 < len(value) <= limit
            and value.isprintable(), f"Expected nonempty, single-line text of up to {limit} characters")


def check_id(value):
    check_text(value, 48)
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", value), "Use a short opaque identifier")


def number(value, low=0, high=math.inf):
    require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high,
            "Expected a finite number in the permitted range")
    return value


def validate_plan(plan):
    required = {"study", "kind", "split", "synthetic", "hypothesis", *ARMS, "controls",
                "repeats", "seed", "gates", "checks", "cases"}
    require(required <= plan.keys() <= required | {"parent"}, "Missing or unknown plan field")
    check_id(plan["study"])
    check_text(plan["hypothesis"], 150)
    require(type(plan["synthetic"]) is bool and plan["split"] in SPLITS, "Invalid origin or split")
    for field in ("seed", "repeats"):
        require(type(plan[field]) is int and plan[field] >= int(field == "repeats"), f"Invalid {field}")
    kind = plan["kind"]
    require(isinstance(kind, str) and re.fullmatch("[a-z][a-z0-9-]{0,30}", kind), "Invalid factor")
    for arm in ARMS:
        require(set(plan[arm]) == {"label", "value"}, "Declare only the label and the varied value per arm")
        check_text(plan[arm]["label"], 32)
        check_text(plan[arm]["value"])
    for key in ("label", "value"):
        require(plan["baseline"][key] != plan["candidate"][key], f"Arms have identical {key}")
    controls = plan["controls"]
    require(isinstance(controls, dict) and kind not in controls, "Varied factor cannot also be fixed")
    for field in {"model", "harness", "environment", "tools", "sampling", "state", "budget", "rubric"} - {kind}:
        check_text(controls[field], 48 if field == "model" else 256)
    require(kind != "rubric", "Use a common rubric to compare graders against independent labels")
    if "validation_lock" in controls:
        require(re.fullmatch("[0-9a-f]{64}", controls["validation_lock"]), "Invalid private cohort digest")
    for key, value in controls.items():
        check_id(key)
        if key == "pass_threshold":
            number(value, -math.inf)
        else:
            check_text(value)
    gates = plan["gates"]
    require({"min_gain_pp", "max_losses", "alpha"} <= gates.keys() <= {
        "min_gain_pp", "max_losses", "alpha", *LIMITS.values()}, "Missing or unknown decision gate")
    number(gates["min_gain_pp"], 0, 100)
    require(0 < number(gates["alpha"]) < 1, "Set alpha between zero and one")
    require(type(gates["max_losses"]) is int and gates["max_losses"] >= 0, "Invalid regression budget")
    for key in LIMITS.values():
        if key in gates:
            number(gates[key])
    checks = plan["checks"]
    require(isinstance(checks, list) and len(checks) <= 4, "Declare up to four component checks")
    for item in checks:
        require(set(item) == {"id", "label", "min_rate"}, "Invalid check fields")
        check_id(item["id"])
        check_text(item["label"], 40)
        number(item["min_rate"], 0, 1)
    for key in ("id", "label"):
        require(len({c[key] for c in checks}) == len(checks), "Duplicate check")
    cases = plan["cases"]
    require(isinstance(cases, list) and cases, "No cases")
    for case in cases:
        require(set(case) == {"id", "family", "checksum", "suite"}, "Invalid case fields")
        check_id(case["id"])
        check_id(case["family"])
        require(re.fullmatch("[a-f0-9]{64}", case["checksum"]), "Expected SHA-256 task checksum")
        require(case["suite"] in ("capability", "regression"), "Invalid suite")
    for key in ("id", "checksum"):
        require(len({c[key] for c in cases}) == len(cases), f"Duplicate case {key}")
    if "parent" in plan:
        require(re.fullmatch("[a-f0-9]{64}", plan["parent"]), "Invalid parent digest")


def make_schedule(plan):
    validate_plan(plan)
    fingerprint = digest(plan)
    configs = {arm: digest({**plan["controls"], plan["kind"]: plan[arm]["value"]}) for arm in ARMS}
    pairs = [(case, repeat) for case in plan["cases"] for repeat in range(1, plan["repeats"] + 1)]
    rng = random.Random(plan["seed"])
    rng.shuffle(pairs)
    start = rng.randrange(2)
    runs = []
    for i, (case, repeat) in enumerate(pairs):
        for arm in (ARMS if (i + start) % 2 else ARMS[::-1]):
            runs.append({"case": case["id"], "checksum": case["checksum"], "repeat": repeat,
                         "arm": arm, "digest": fingerprint, "config_digest": configs[arm]})
    return {"digest": fingerprint, "plan": plan, "runs": runs}


def verify_schedule(schedule):
    require(canonical(schedule) == canonical(make_schedule(schedule["plan"])),
            "Schedule drift. Restore the original plan, control values and run order")


def index_results(schedule, rows):
    expected = {(r["arm"], r["case"], r["repeat"]): r for r in schedule["runs"]}
    check_ids = {c["id"] for c in schedule["plan"]["checks"]}
    indexed = {}
    for row in rows:
        key = row["arm"], row["case"], row["repeat"]
        identity = expected.pop(key, None)
        require(identity and type(row["repeat"]) is int and all(row[k] == v for k, v in identity.items()),
                "Unplanned, repeated or mismatched observation")
        require(row.keys() == identity.keys() | {"passed", "checks", "critical", "latency_s", "cost_usd", "tokens"},
                "Expected a completed measurement. Resolve execution errors separately")
        require(type(row["passed"]) is bool and type(row["critical"]) is bool, "Invalid outcome flags")
        require(isinstance(row["checks"], dict) and row["checks"].keys() == check_ids
                and all(type(v) is bool for v in row["checks"].values()), "Missing or invalid component checks")
        for field in ("cost_usd", "latency_s", "tokens"):
            if row[field] is not None:
                number(row[field])
        require(row["tokens"] is None or type(row["tokens"]) is int, "Tokens must be integers")
        indexed[key] = row
    require(not expected, f"Incomplete comparison, {len(expected)} measurements missing")
    return indexed


def mcnemar(wins, losses):
    """Exact two-sided binomial tail on discordant independent cases."""
    n = wins + losses
    if abs(wins - losses) <= 1:
        return 1.0
    term = total = 1
    for i in range(1, min(wins, losses) + 1):
        term = term * (n - i + 1) // i
        total += term
    return 2 * total / (1 << n)


def paired_score_interval(wins, losses, n, alpha):
    """Invert Tango's two-sided paired score test. Return candidate minus baseline in pp."""
    delta = (wins - losses) / n
    discordance = (wins + losses) / n
    # Use the lower tail to retain precision at high confidence levels.
    if alpha / 2 == 0:
        return [-100.0, 100.0]
    z2 = statistics.NormalDist().inv_cdf(alpha / 2) ** 2

    def endpoint(bound):
        inside, outside = delta, bound
        for _ in range(60):
            trial = (inside + outside) / 2
            # Constrained MLE of the discordant fraction for this hypothesized difference.
            linear = discordance + delta * trial
            constant = delta * trial - (1 - discordance) * trial**2
            root = (linear + math.sqrt(max(0, linear**2 - 4 * constant))) / 2
            q = min(1, max(abs(trial), root))
            if n * (delta - trial)**2 <= z2 * (q - trial**2):
                inside = trial
            else:
                outside = trial
        return 100 * inside

    return [endpoint(-1), endpoint(1)]


def uncertainty(base, candidate, wins, losses, n, families, alpha):
    """Keep each pair together. Repeats determine reliability, not the sample size."""
    reason = None
    if n != families:
        reason = "Several tasks share a family."
    elif n < 2:
        reason = "Only one task pair was observed."
    result = {"confidence_level": 1 - alpha, "method": "Tango paired score",
              "delta_ci_pp": None, "sd_overlap_pct": None, "unavailable_reason": reason}
    intervals = []
    for arm in (base, candidate):
        rate = arm["reliable"]
        # Exact SD of the empirical task-bootstrap distribution of this rate.
        sd = None if reason else math.sqrt(rate * (1 - rate) / n)
        arm["rate_bootstrap_sd"] = sd
        if sd is not None:
            intervals.append((max(0, rate - sd), min(1, rate + sd)))
    if not reason:
        low = max(a for a, _ in intervals)
        high = min(b for _, b in intervals)
        result["sd_overlap_pct"] = [100 * low, 100 * high] if low <= high else []
        result["delta_ci_pp"] = paired_score_interval(wins, losses, n, alpha)
    return result


def aggregate(plan, indexed, arm):
    groups = [[indexed[arm, case["id"], repeat] for repeat in range(1, plan["repeats"] + 1)]
              for case in plan["cases"]]
    attempts = [r for group in groups for r in group]
    all_pass = [all(r["passed"] for r in group) for group in groups]
    stats = {
        "label": plan[arm]["label"], "reliable": statistics.mean(all_pass),
        "any_pass": statistics.mean(any(r["passed"] for r in group) for group in groups),
        "success": statistics.mean(r["passed"] for r in attempts),
        "critical": sum(r["critical"] for r in attempts),
    }
    for field in ("cost_usd", "latency_s", "tokens"):
        values = [r[field] for r in attempts]
        metric = "p95_s" if field == "latency_s" else field
        stats[metric] = None
        if None not in values:
            stats[metric] = (sorted(values)[math.ceil(0.95 * len(values)) - 1]
                             if metric == "p95_s" else statistics.mean(values))
    return stats, all_pass, {c["id"]: statistics.mean(r["checks"][c["id"]] for r in attempts)
                             for c in plan["checks"]}


def assess(plan, summary):
    """Separate the plain-language decision from its detailed evidence."""
    gates, candidate = plan["gates"], summary["candidate"]
    failures, missing = [], []
    improved = summary["delta_pp"] > 0
    if candidate["critical"]:
        failures.append(("The candidate had a critical failure.",
                         "No critical failures are allowed."))
    if summary["regression_failures"]:
        count = summary["regression_failures"]
        failures.append(("The candidate failed a required regression test.",
                         f"The candidate failed {count} required regression {'test' if count == 1 else 'tests'}."))
    if summary["losses"] > gates["max_losses"]:
        failures.append(("The candidate lost too many previously reliable tasks.",
                         f"At most {gates['max_losses']} previously reliable tasks may regress."
                         if gates['max_losses'] > 1 else
                         ("Only one previously reliable task may regress." if gates['max_losses'] else
                          "No previously reliable task may regress.")))
    for check in summary["checks"]:
        if check["candidate"] < check["min_rate"]:
            failures.append(("A required quality check fell short.",
                             f"{check['label']} fell below the minimum of {check['min_rate']:.1%}."))
    labels = {"tokens": "average token use", "p95_s": "95th-percentile latency", "cost_usd": "average cost"}
    units = {"tokens": " tokens", "p95_s": " s", "cost_usd": " USD"}
    for field, limit in LIMITS.items():
        if limit not in gates:
            continue
        label = labels[field]
        if candidate[field] is None:
            missing.append(("A required resource measurement is missing.",
                            f"Missing data prevent checking {label}."))
        elif candidate[field] > gates[limit]:
            failures.append((f"The candidate exceeded the limit for {label}.",
                             f"The limit for {label} was {gates[limit]:g}{units[field]}."))
    if not improved or summary["delta_pp"] < gates["min_gain_pp"]:
        failures.append(("The candidate fell short of the required improvement." if improved else
                         "The candidate did not improve reliability.",
                         f"Reliability must improve by at least {gates['min_gain_pp']:g} percentage points."
                         if gates["min_gain_pp"] else "Reliability must increase."))
    limits = [detail for _, detail in failures + missing]
    if summary["p_value"] is None:
        missing.append(("Related tasks prevent an independent comparison.",
                        "Use independent families or a prespecified analysis of grouped outcomes."))
    elif summary["p_value"] > gates["alpha"]:
        missing.append(("The evidence is too weak to confirm a difference.",
                        f"The p-value exceeds the prespecified threshold of {gates['alpha']:g}."))
    findings = failures + missing
    if failures:
        decision = "Keep the baseline"
        if plan["kind"] == "harness":
            decision = "Keep " + summary["baseline"]["label"]
        elif plan["kind"] == "plugin" and plan["baseline"]["value"] == "disabled":
            decision = "Keep the plugin disabled"
    elif missing:
        decision = "Insufficient evidence"
    elif plan["split"] == "development":
        decision = "Proceed to validation"
    else:
        decision = "Criteria met on this sample"

    if findings:
        takeaway = findings[0][0]
        if improved and summary["regression_failures"] and not candidate["critical"]:
            takeaway = (f"{candidate['label']} passed more tasks consistently but failed a required regression test."
                        if plan["kind"] == "harness" else
                        "Reliability improved, but the candidate failed a required regression test.")
    else:
        takeaway = ("Reliability improved with no previously reliable tasks lost."
                    if not summary["losses"] else "Reliability improved within the agreed limits.")
    if plan["split"] != "development":
        action = ("Retain the baseline and use fresh private cases for any new study."
                  if findings else "Review the remaining requirements before adopting the tested version.")
    elif failures:
        action = ("Reproduce the regression in development before testing another change."
                  if summary["regression_failures"] else "Isolate the failure in development and test one change.")
    elif missing:
        action = "Resolve the evidence gap before making a decision."
    else:
        action = "Freeze the candidate and validate it on unseen task families."
    if plan["synthetic"]:
        action = "Run both configurations on real tasks before making a decision."
    reasons = [detail for _, detail in findings] or ["The candidate met every prespecified criterion."]
    return {"decision": decision, "takeaway": takeaway, "next_step": action,
            "gate_findings": reasons, "meets_gates": not findings, "reasons": reasons[:3],
            "limits": limits}


def compare(schedule, rows):
    verify_schedule(schedule)
    plan = schedule["plan"]
    indexed = index_results(schedule, rows)
    base, a, rates_a = aggregate(plan, indexed, "baseline")
    candidate, b, rates_b = aggregate(plan, indexed, "candidate")
    n = len(a)
    families = len({case["family"] for case in plan["cases"]})
    wins = sum(y and not x for x, y in zip(a, b))
    losses = sum(x and not y for x, y in zip(a, b))
    summary = {key: plan[key] for key in ("study", "kind", "split", "synthetic", "hypothesis", "repeats", "gates")}
    summary.update(
        model=plan["controls"].get("model", "Varies by configuration"),
        digest=schedule["digest"], evidence_digest=digest([indexed[k] for k in sorted(indexed)]),
        cases=n, families=families, baseline=base, candidate=candidate,
        wins=wins, losses=losses, ties=n - wins - losses, delta_pp=(wins - losses) * 100 / n,
        uncertainty=uncertainty(base, candidate, wins, losses, n, families, plan["gates"]["alpha"]),
        p_value=mcnemar(wins, losses) if n == families else None,
        regression_failures=sum(not passed and c["suite"] == "regression" for c, passed in zip(plan["cases"], b)),
        checks=[{**c, "baseline": rates_a[c["id"]], "candidate": rates_b[c["id"]]} for c in plan["checks"]],
    )
    summary.update(assess(plan, summary))
    return summary


def next_round(schedule, rows, change):
    """Create a new development round, leaving past artifacts and frozen controls untouched."""
    summary = compare(schedule, rows)
    require(summary["split"] == "development", "Private evaluation cannot drive another iteration")
    require(change.keys() == {"study", "hypothesis", "candidate", "failure", "preserve"},
            "Declare the study, hypothesis, candidate, failure and preserve case IDs")
    plan = schedule["plan"]
    require(change["study"] != plan["study"] and change["candidate"]["value"] != plan["candidate"]["value"],
            "Use a new study ID and a changed candidate")
    for name, passed in (("failure", False), ("preserve", True)):
        sample = [row for row in rows if row["case"] == change[name] and row["arm"] == "candidate"]
        require(sample and all(row["passed"] and not row["critical"] and all(row["checks"].values())
                               for row in sample) == passed, f"Missing development evidence for {name}")
    parent = digest({"protocol": schedule["digest"], "results": summary["evidence_digest"], "change": change})
    return make_schedule({**plan, **{k: change[k] for k in ("study", "candidate", "hypothesis")}, "parent": parent})


def validation_schedule(schedule, rows, private_bytes):
    """Bind the qualifying frozen pair to an independently held cohort."""
    summary = compare(schedule, rows)
    plan = schedule["plan"]
    require(plan["split"] == "development" and summary["meets_gates"],
            "Only a qualifying development result can advance")
    require(hashlib.sha256(private_bytes).hexdigest() == plan["controls"].get("validation_lock"),
            "Private case file differs from the predeclared SHA-256 or no lock was supplied")
    private = read_json(private_bytes)
    require(private.keys() == {"study", "cases"} and private["study"] != plan["study"],
            "Provide a fresh study ID and the sealed validation cases only")
    frozen = make_schedule({**plan, **private, "split": "validation",
                            "parent": digest([schedule["digest"], summary["evidence_digest"]])})
    for key in ("id", "family", "checksum"):
        development = {case[key] for case in plan["cases"]}
        require(development.isdisjoint(case[key] for case in private["cases"]),
                f"Development and validation share a case {key}")
    return frozen


def demo_rows(schedule):
    """Deterministic teaching fixtures only. Never generate results for a user's plan."""
    for run in schedule["runs"]:
        i = int(run["case"][1:])
        b = run["arm"] == "candidate"
        is_plugin = schedule["plan"]["kind"] == "plugin"
        passed = i <= (11 if is_plugin else 9) if b else i <= (5 if is_plugin else 7)
        if b and not is_plugin and i == 2:
            passed = False
        tool = passed or run["repeat"] == 1
        evidence = passed or run["repeat"] in (2, 3)
        yield {**run, "passed": passed or (i == 12 and run["repeat"] == 1), "critical": False,
               "checks": {"tool": tool, "evidence": evidence}, "cost_usd": (0.018 if b else 0.016) + i / 10000,
               "latency_s": 5 + i / 3 + run["repeat"] / 2 - int(b), "tokens": 1250 + i * 10 + 80 * b}


def report(schedule, rows, output):
    from component_report import write_reports

    summary = compare(schedule, rows)
    output.mkdir(parents=True, exist_ok=True)
    require(not any((output / name).exists() for name in ("summary.json", "report.md", "report.pdf", "reliability.svg")),
            "Choose a fresh report directory")
    write_reports(summary, output)
    write_new(output / "summary.json", summary)
    print(("Synthetic example. " if summary["synthetic"] else "") + summary["decision"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name, files in (("plan", ["plan"]), ("report", ["schedule", "results"]),
                        ("validate", ["schedule", "results", "private_cases"]),
                        ("iterate", ["schedule", "results", "change"]), ("demo", [])):
        sub = commands.add_parser(name)
        for key in files:
            sub.add_argument(key, type=Path)
        if name == "demo":
            sub.add_argument("example", choices=("plugin", "harness"))
        sub.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.cmd == "plan":
        write_new(args.out, make_schedule(read_json(args.plan.read_bytes())))
    elif args.cmd == "demo":
        schedule = make_schedule(read_json((EXAMPLES / f"{args.example}.json").read_bytes()))
        require(schedule["plan"]["synthetic"] is True, "Demos must remain synthetic")
        rows = list(demo_rows(schedule))
        write_new(args.out / "schedule.json", schedule)
        with (args.out / "results.jsonl").open("x", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(canonical(row) + "\n")
        report(schedule, rows, args.out)
    else:
        schedule = read_json(args.schedule.read_bytes())
        with args.results.open(encoding="utf-8-sig") as f:
            rows = [read_json(line) for line in f if line.strip()]
        if args.cmd == "iterate":
            write_new(args.out, next_round(schedule, rows, read_json(args.change.read_bytes())))
        elif args.cmd == "validate":
            write_new(args.out, validation_schedule(schedule, rows, args.private_cases.read_bytes()))
        else:
            report(schedule, rows, args.out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, ImportError) as exc:
        sys.exit(f"Comparison stopped: {exc}")
