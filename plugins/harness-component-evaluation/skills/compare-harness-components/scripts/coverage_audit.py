"""Check paired evidence coverage without calculating performance or changing inputs."""

import argparse
from collections import Counter
from pathlib import Path
import sys

import compare_components as cmp


RESOURCES = ("latency_s", "cost_usd", "tokens")
MEASUREMENTS = {"passed", "critical", "checks", *RESOURCES}
INVALID = (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError)


def audit(schedule, lines):
    """Audit JSONL lines independently. Only uniquely valid slots count towards coverage."""
    cmp.verify_schedule(schedule)
    plan = schedule["plan"]
    expected = {(r["arm"], r["case"], r["repeat"]): r for r in schedule["runs"]}
    development = plan["split"] == "development"
    seen, issues = Counter(), Counter()
    valid, details = {}, []
    received = 0

    def issue(kind, line):
        issues[kind] += 1
        if development:
            details.append({"issue": kind, "line": line})

    for line_no, raw in enumerate(lines, start=1):
        if line_no == 1:
            raw = raw.removeprefix(b"\xef\xbb\xbf" if isinstance(raw, bytes) else "\ufeff")
        if not raw.strip():
            continue
        received += 1
        try:
            row = cmp.read_json(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except INVALID:
            issue("malformed_json", line_no)
            continue
        if not {"arm", "case", "repeat"} <= row.keys():
            issue("missing_identity", line_no)
            continue
        key = row["arm"], row["case"], row["repeat"]
        if (not isinstance(key[0], str) or not isinstance(key[1], str)
                or type(key[2]) is not int or key not in expected):
            issue("unexpected_observation", line_no)
            continue
        seen[key] += 1
        if seen[key] > 1:
            issue("duplicate", line_no)
        planned = expected[key]
        try:
            # Reuse the exact scoring contract without assuming the other slots are present.
            cmp.index_results({"plan": plan, "runs": [planned]}, [row])
        except INVALID:
            if not planned.keys() <= row.keys():
                kind = "missing_identity"
            elif any(row[k] != v for k, v in planned.items()):
                kind = "identity_drift"
            elif not MEASUREMENTS <= row.keys():
                kind = "missing_measurement"
            else:
                kind = "invalid_measurement"
            issue(kind, line_no)
            continue
        valid[key] = [field for field in RESOURCES if row[field] is None]

    resources = {arm: dict.fromkeys(RESOURCES, 0) for arm in cmp.ARMS}
    slots = dict.fromkeys(("valid", "missing", "duplicate", "invalid"), 0)
    pairs = dict.fromkeys(("both", "baseline_only", "candidate_only", "neither"), 0)
    for case in plan["cases"]:
        for repeat in range(1, plan["repeats"] + 1):
            covered = []
            for arm in cmp.ARMS:
                key = arm, case["id"], repeat
                if not seen[key]:
                    state = "missing"
                elif seen[key] > 1:
                    state = "duplicate"
                elif key not in valid:
                    state = "invalid"
                else:
                    state = "valid"
                    covered.append(arm)
                    for field in valid[key]:
                        resources[arm][field] += 1
                slots[state] += 1
                if development and (state != "valid" or valid[key]):
                    entry = {"case": case["id"], "repeat": repeat, "arm": arm, "state": state}
                    if state == "valid":
                        entry["unmeasured"] = valid[key]
                    details.append(entry)
            pair = "both" if len(covered) == 2 else covered[0] + "_only" if covered else "neither"
            pairs[pair] += 1

    result = {"split": plan["split"], "synthetic": plan["synthetic"],
              "complete": slots["valid"] == len(expected) and not issues,
              "planned_pairs": len(expected) // 2, "pairs": pairs, "slots": slots,
              "received_rows": received, "row_issues": dict(issues), "unmeasured": resources}
    if development:
        result["details"] = details
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        schedule = cmp.read_json(args.schedule.read_bytes())
        with args.results.open("rb") as stream:
            data = audit(schedule, stream)
        cmp.write_new(args.out, data)
    except OSError:
        print("Cannot read the inputs or create a new output file.", file=sys.stderr)
        return 2
    except INVALID:
        print("The frozen schedule is malformed or has changed.", file=sys.stderr)
        return 2
    prefix = "Synthetic example. " if data["synthetic"] else ""
    slots = data["slots"]
    print(f"{prefix}{data['pairs']['both']} of {data['planned_pairs']} pairs complete. "
          f"{data['received_rows']} rows received. {sum(data['row_issues'].values())} row issues.")
    if not data["complete"]:
        print(f"Scheduled slots with no row {slots['missing']}, duplicates {slots['duplicate']}, "
              f"one invalid row {slots['invalid']}.")
    missing = {f: sum(row[f] for row in data["unmeasured"].values()) for f in RESOURCES}
    if any(missing.values()):
        print("Unmeasured values in valid slots   " + "   ".join(f"{k} {v}" for k, v in missing.items()))
    return 0 if data["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
