"""Count matched outcomes from a verified plan and its complete index_results mapping."""


_OUTCOMES = {
    (True, True): "both",
    (True, False): "baseline_only",
    (False, True): "candidate_only",
    (False, False): "neither",
}


def _counts():
    return {"total": 0, "both": 0, "baseline_only": 0, "candidate_only": 0, "neither": 0}


def _observe(row, a, b):
    row["total"] += 1
    row[_OUTCOMES[a, b]] += 1


def _task_row(label):
    return {"label": label, **_counts(), "baseline": {"partial": 0, "zero": 0},
            "candidate": {"partial": 0, "zero": 0}}


def _group(groups, label):
    if label not in groups:
        groups[label] = _task_row(label)
    return groups[label]


def _pairs(indexed, case_id, repeats):
    for repeat in range(1, repeats + 1):
        yield indexed["baseline", case_id, repeat], indexed["candidate", case_id, repeat]


def breakdown(plan, indexed):
    """Return aggregate counts only. Task and check rows count passes, incident rows count events.

    Subgroups use approved display labels in plan order and are limited to development.
    A task passes only if every repeat passes. Checks and incidents use matched attempts.
    """
    overall = _task_row("All tasks")
    suites, categories, regression_counts = {}, {}, {}
    checks = {check["id"]: {"label": check["label"], **_counts()} for check in plan["checks"]}
    failed, critical = _counts(), _counts()
    development = plan.get("split") == "development"
    by_category = development and any("category" in case for case in plan["cases"])
    repeats = plan["repeats"]
    for case in plan["cases"]:
        groups = [overall]
        if development:
            groups.append(_group(suites, case["suite"].capitalize()))
        if by_category:
            label = case.get("category", "Uncategorized")
            groups.append(_group(categories, label))
            regression_counts[label] = regression_counts.get(label, 0) + (case["suite"] == "regression")

        passed_a = passed_b = 0
        for a, b in _pairs(indexed, case["id"], repeats):
            passed_a += a["passed"]
            passed_b += b["passed"]
            _observe(failed, not a["passed"], not b["passed"])
            _observe(critical, a["critical"], b["critical"])
            for key, row in checks.items():
                _observe(row, a["checks"][key], b["checks"][key])

        for group in groups:
            _observe(group, passed_a == repeats, passed_b == repeats)
            for arm, passed in (("baseline", passed_a), ("candidate", passed_b)):
                if passed < repeats:
                    group[arm]["partial" if passed else "zero"] += 1

    # The closest union of whole categories includes each category with a
    # regression majority. A single differing task is exposed by subtraction.
    distance = sum(min(count, categories[label]["total"] - count)
                   for label, count in regression_counts.items())
    return {"show_regression_note": distance > 1,
            "overall": overall, "suites": list(suites.values()), "categories": list(categories.values()),
            "checks": list(checks.values()), "failed_attempts": failed, "critical_attempts": critical}


def development_cases(plan, indexed):
    """Build a separate private drilldown. Only failed checks have repeat numbers listed."""
    if plan.get("split") != "development":
        raise ValueError("Case details are available only for development")
    rows = []
    for case in plan["cases"]:
        row = {"case": case["id"], "suite": case["suite"]}
        if "category" in case:
            row["category"] = case["category"]
        for arm in ("baseline", "candidate"):
            row[arm] = {"passed": 0, "failed_attempts": [], "critical_attempts": [], "failed_checks": {}}
        for repeat, (a, b) in enumerate(_pairs(indexed, case["id"], plan["repeats"]), 1):
            for details, trial in ((row["baseline"], a), (row["candidate"], b)):
                if trial["passed"]:
                    details["passed"] += 1
                else:
                    details["failed_attempts"].append(repeat)
                if trial["critical"]:
                    details["critical_attempts"].append(repeat)
                for check in plan["checks"]:
                    key = check["id"]
                    if not trial["checks"][key]:
                        details["failed_checks"].setdefault(key, []).append(repeat)
        row["outcome"] = _OUTCOMES[not row["baseline"]["failed_attempts"], not row["candidate"]["failed_attempts"]]
        rows.append(row)
    return rows


def check_outcomes(plan, indexed):
    """Cross-tabulate each check and task outcome on the same development attempt."""
    if plan.get("split") != "development":
        raise ValueError("Check and task cross-tabs are available only for development")
    cells = {
        (True, True): "task_pass_check_pass",
        (True, False): "task_pass_check_miss",
        (False, True): "task_fail_check_pass",
        (False, False): "task_fail_check_miss",
    }
    counts = {arm: {check["id"]: dict.fromkeys(cells.values(), 0) for check in plan["checks"]}
              for arm in ("baseline", "candidate")}
    for (arm, _, _), trial in indexed.items():
        for check, passed in trial["checks"].items():
            counts[arm][check][cells[trial["passed"], passed]] += 1
    return counts
