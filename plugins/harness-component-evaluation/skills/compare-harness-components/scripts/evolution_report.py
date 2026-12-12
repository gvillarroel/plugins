"""Build a neutral, aggregate view of linked development rounds."""

from compare_components import uncertainty
from component_report import RateBrief


def _diagnostics(plan, records):
    k = plan["repeats"]
    return {
        "mixed": sum(0 < r["passes"] < k for r in records),
        "zero": sum(r["passes"] == 0 for r in records),
        "failures": sum(k - r["passes"] for r in records),
        "critical": sum(r["critical"] for r in records),
        "misses": [sum(r["check_misses"][c["id"]] for r in records) for c in plan["checks"]],
    }


def _groups(cases, transitions):
    """Return only group counts. Suppress a split that would identify individual tasks."""
    outcomes = {case: key for key, ids in transitions.items() for case in ids}
    groups = {}
    for case in cases:
        label = case.get("category", case["suite"].capitalize())
        counts = groups.setdefault(label, dict.fromkeys(transitions, 0))
        counts[outcomes[case["id"]]] += 1
    if len(groups) < 2 or any(sum(counts.values()) < 2 for counts in groups.values()):
        return {}
    return groups


def aggregate(plan, revision, before, after, transitions):
    """Allowlist public fields before rendering. The two chart bars are candidate revisions."""
    n = len(plan["cases"])
    counts = transitions["candidate"]["counts"]
    families = len({case["family"] for case in plan["cases"]})
    first = {"label": plan["candidate"]["label"], "reliable": (counts["retained"] + counts["lost"]) / n}
    second = {"label": revision["label"], "reliable": (counts["retained"] + counts["gained"]) / n}
    if first["label"] == second["label"]:
        first["label"], second["label"] = "Round 1", "Round 2"
    interval = uncertainty(first, second, counts["gained"], counts["lost"], n, families, plan["gates"]["alpha"])
    return {
        "synthetic": plan["synthetic"], "cases": n, "repeats": plan["repeats"],
        "first": first, "second": second, "fixed_label": plan["baseline"]["label"],
        "uncertainty": interval, "delta_pp": transitions["candidate"]["rate_change_pp"],
        "candidate_counts": counts, "baseline_counts": transitions["baseline"]["counts"],
        "groups": _groups(plan["cases"], transitions["candidate"]["cases"]),
        "checks": [check["label"] for check in plan["checks"]],
        "diagnostics": [_diagnostics(plan, round_data[arm].values())
                        for arm in ("candidate", "baseline") for round_data in (before, after)],
    }


def _transition_row(label, counts):
    return (label, str(sum(counts.values())),
            *(str(counts[k]) for k in ("retained", "lost", "gained", "neither")))


class EvolutionBrief(RateBrief):
    """Compare observations across rounds without a selection or deployment rule."""

    def __init__(self, data):
        super().__init__({**data, "baseline": data["first"], "candidate": data["second"]})
        self.title = "Changes across development rounds"
        self.chart_heading = "Tasks passed on every attempt by revision"
        self.direction = "round 2 minus round 1"
        columns = ("Tasks", "Both rounds", "Round 1 only", "Round 2 only", "Neither round")
        rows = [_transition_row("Candidate", data["candidate_counts"]),
                _transition_row("Fixed baseline", data["baseline_counts"])]
        self.tables = [("Task transitions", ("Configuration", *columns), rows)]
        group_table = None
        if data["groups"]:
            categories = [_transition_row(label, counts) for label, counts in data["groups"].items()]
            group_table = ("Candidate transitions by task group", ("Task group", *columns), categories)

        n, k = data["cases"], data["repeats"]
        diagnostics = data["diagnostics"]
        rows = []
        if k > 1:
            rows.append(("Tasks with mixed results", *(str(d["mixed"]) for d in diagnostics)))
            rows.append(("Tasks never passed", *(str(d["zero"]) for d in diagnostics)))
        rows.append(("Failed attempts", *(str(d["failures"]) for d in diagnostics)))
        for i, label in enumerate(data["checks"]):
            rows.append((label + " (misses)", *(str(d["misses"][i]) for d in diagnostics)))
        rows.append(("Critical failures", *(str(d["critical"]) for d in diagnostics)))
        self.tables.append(("Task consistency and failures",
                            ("Measure", "Candidate R1", "Candidate R2", "Baseline R1", "Baseline R2"), rows))

        if group_table:
            self.tables.insert(1 if len(data["groups"]) <= 4 else 2, group_table)

        baseline = data["baseline_counts"]
        initial = baseline["retained"] + baseline["lost"]
        revised = baseline["retained"] + baseline["gained"]
        self.details = [
            f'The fixed baseline, {data["fixed_label"]}, passed every attempt on {initial} of {n} tasks '
            f'in round 1 (R1) and {revised} of {n} in round 2 (R2).',
            f'Each round used the same {n} tasks with {k} {"attempt" if k == 1 else "attempts"} per task '
            f'({n*k} per configuration). The changes describe repeated development runs. '
            'They do not isolate the effect of the revision.',
        ]
        if data["uncertainty"]["delta_ci_pp"] is not None:
            self.details.append("Whiskers show one bootstrap SD. The approximate paired score interval reflects "
                                "task sampling only. Changes are in percentage points (pp).")
