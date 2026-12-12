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

from paired_details import breakdown, check_outcomes, development_cases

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


def read_rows(path):
    """Open evidence on first iteration, skipping blank lines as in the audit."""
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield read_json(line)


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
    categorized = any("category" in case for case in cases)
    fields = {"id", "family", "checksum", "suite"} | ({"category"} if categorized else set())
    for case in cases:
        require(set(case) == fields, "Invalid case fields. Supply category on every case or omit it throughout")
        if categorized:
            check_text(case["category"], 38)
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
    plan = schedule["plan"]
    # Reject impossible coverage before expanding a corrupted repeat count.
    require(type(plan["repeats"]) is int and isinstance(schedule["runs"], list)
            and len(schedule["runs"]) == len(ARMS) * len(plan["cases"]) * plan["repeats"],
            "Schedule drift. Run count differs from the plan")
    require(canonical(schedule) == canonical(make_schedule(plan)),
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


def evidence_digest(indexed):
    return digest([indexed[key] for key in sorted(indexed)])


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
        "usage_counts": {},
    }
    for field in ("cost_usd", "latency_s", "tokens"):
        values = [r[field] for r in attempts]
        metric = "p95_s" if field == "latency_s" else field
        stats["usage_counts"][field] = sum(value is not None for value in values)
        stats[metric] = None
        if None not in values:
            stats[metric] = (sorted(values)[math.ceil(0.95 * len(values)) - 1]
                             if metric == "p95_s" else statistics.mean(values))
    return stats, all_pass, {c["id"]: statistics.mean(r["checks"][c["id"]] for r in attempts)
                             for c in plan["checks"]}


def assess(plan, summary):
    """Private machine checks for validation eligibility. Reports use observations only."""
    gates, candidate = plan["gates"], summary["candidate"]
    findings = []

    def record(metric, value, comparison, threshold):
        findings.append({"metric": metric, "observed": value, "comparison": comparison, "threshold": threshold})

    if candidate["critical"]:
        record("critical", candidate["critical"], "==", 0)
    if summary["regression_failures"]:
        record("regression_failures", summary["regression_failures"], "==", 0)
    if summary["losses"] > gates["max_losses"]:
        record("losses", summary["losses"], "<=", gates["max_losses"])
    for check in summary["checks"]:
        if check["candidate"] < check["min_rate"]:
            record("checks." + check["id"], check["candidate"], ">=", check["min_rate"])
    for field, limit in LIMITS.items():
        if limit in gates and (candidate[field] is None or candidate[field] > gates[limit]):
            record(field, candidate[field], "<=", gates[limit])
    if summary["delta_pp"] <= 0 or summary["delta_pp"] < gates["min_gain_pp"]:
        record("delta_pp", summary["delta_pp"], ">=" if gates["min_gain_pp"] else ">", gates["min_gain_pp"])
    if summary["p_value"] is None or summary["p_value"] > gates["alpha"]:
        record("p_value", summary["p_value"], "<=", gates["alpha"])
    return {"gate_findings": findings, "meets_gates": not findings}


def compare(schedule, rows):
    verify_schedule(schedule)
    indexed = index_results(schedule, rows)
    return _compare_indexed(schedule, indexed)


def _compare_indexed(schedule, indexed):
    plan = schedule["plan"]
    base, a, rates_a = aggregate(plan, indexed, "baseline")
    candidate, b, rates_b = aggregate(plan, indexed, "candidate")
    n = len(a)
    families = len({case["family"] for case in plan["cases"]})
    matched = breakdown(plan, indexed)
    wins = matched["overall"]["candidate_only"]
    losses = matched["overall"]["baseline_only"]
    summary = {key: plan[key] for key in ("study", "kind", "split", "synthetic", "hypothesis", "repeats", "gates")}
    summary.update(
        model=plan["controls"].get("model", "Varies by configuration"),
        digest=schedule["digest"], evidence_digest=evidence_digest(indexed),
        cases=n, families=families, baseline=base, candidate=candidate, breakdown=matched,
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
    return prepare_iteration(schedule, rows, change)[0]


def prepare_iteration(schedule, rows, change):
    """Return the linked schedule, validated observations and their digest for replay."""
    require(schedule["plan"]["split"] == "development", "Private evaluation cannot drive another iteration")
    verify_schedule(schedule)
    indexed = index_results(schedule, rows)
    require(change.keys() == {"study", "hypothesis", "candidate", "failure", "preserve"},
            "Declare the study, hypothesis, candidate, failure and preserve case IDs")
    plan = schedule["plan"]
    require(change["study"] != plan["study"] and change["candidate"]["value"] != plan["candidate"]["value"],
            "Use a new study ID and a changed candidate")
    for name, passed in (("failure", False), ("preserve", True)):
        sample = [row for (arm, case, _), row in indexed.items() if case == change[name] and arm == "candidate"]
        require(sample and all(row["passed"] and not row["critical"] and all(row["checks"].values())
                               for row in sample) == passed, f"Missing development evidence for {name}")
    proof = evidence_digest(indexed)
    parent = digest({"protocol": schedule["digest"], "results": proof, "change": change})
    revision = {k: change[k] for k in ("study", "candidate", "hypothesis")}
    return make_schedule({**plan, **revision, "parent": parent}), indexed, proof


def validation_schedule(schedule, rows, private_bytes):
    """Bind the qualifying frozen pair to an independently held cohort."""
    plan = schedule["plan"]
    require(plan["split"] == "development", "Only a development schedule can advance")
    summary = compare(schedule, rows)
    require(summary["meets_gates"], "Only a qualifying development result can advance")
    require("validation_lock" in plan["controls"], "No private cohort digest was predeclared")
    if isinstance(private_bytes, Path):
        private_bytes = private_bytes.read_bytes()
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


def separate_report_dir(private, public):
    """Check physical paths before creating any public or private outputs."""
    source, target = private.resolve(), public.resolve()
    require(not source.is_relative_to(target) and not target.is_relative_to(source),
            "Keep private evidence outside the report directory")
    require(not public.exists() and not public.is_symlink(), "Choose a fresh report directory")


def report(schedule, rows, output, report_dir=None):
    from component_report import write_reports

    verify_schedule(schedule)
    indexed = index_results(schedule, rows)
    summary = _compare_indexed(schedule, indexed)
    if report_dir is not None:
        separate_report_dir(output, report_dir)
    output.mkdir(parents=True, exist_ok=True)
    outputs = ("summary.json", "report.md", "report.pdf", "reliability.svg", "development-cases.json")
    require(not any(path.exists() or path.is_symlink() for path in (output / name for name in outputs)),
            "Choose a fresh report directory")
    if report_dir is not None:
        report_dir.mkdir(parents=True, exist_ok=False)
    write_reports(summary, report_dir if report_dir is not None else output)
    write_new(output / "summary.json", summary)
    if summary["split"] == "development":
        write_new(output / "development-cases.json", {
            "digest": summary["digest"], "evidence_digest": summary["evidence_digest"],
            "synthetic": summary["synthetic"], "repeats": summary["repeats"],
            "cases": development_cases(schedule["plan"], indexed),
            "check_outcomes": check_outcomes(schedule["plan"], indexed),
        })
    prefix = "Synthetic example. " if summary["synthetic"] else ""
    print(f"{prefix}Paired tasks: {summary['cases']}. Difference: {summary['delta_pp']:+.1f} pp.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name, files in (("plan", ["plan"]), ("report", ["schedule", "results"]),
                        ("validate", ["schedule", "results", "private_cases"]),
                        ("iterate", ["schedule", "results", "change"]), ("demo", [])):
        sub = commands.add_parser(name)
        for key in files:
            sub.add_argument(key, type=Path)
        if name == "report":
            sub.add_argument("--report-dir", type=Path, help="New, separate directory for Markdown, SVG and PDF")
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
        if args.cmd in ("iterate", "validate"):
            require(schedule["plan"]["split"] == "development", "Expected a development schedule")
            verify_schedule(schedule)
        rows = read_rows(args.results)
        if args.cmd == "iterate":
            write_new(args.out, next_round(schedule, rows, read_json(args.change.read_bytes())))
        elif args.cmd == "validate":
            write_new(args.out, validation_schedule(schedule, rows, args.private_cases))
        else:
            report(schedule, rows, args.out, args.report_dir)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, OverflowError, ImportError) as exc:
        sys.exit(f"Comparison stopped: {exc}")
