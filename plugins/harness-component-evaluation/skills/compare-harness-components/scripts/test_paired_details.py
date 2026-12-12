"""Verify paired counts and keep case evidence out of aggregate reports."""

import json
import unittest

import compare_components as cmp
from paired_details import breakdown, check_outcomes, development_cases


def sample():
    plan = {"split": "development", "repeats": 3, "cases": [],
            "checks": [{"id": "internal-tool", "label": "Tool selection"},
                       {"id": "internal-source", "label": "Grounding"}]}
    indexed = {}
    # Each string describes three repeats. A critical incident can accompany a pass.
    for i, (a, b, critical_a, critical_b, category) in enumerate([
            ("111", "111", "010", "110", "Lookup"),
            ("111", "010", "100", "000", "Uncategorized"),
            ("000", "111", "000", "001", "Lookup"),
            ("101", "011", "010", "010", "Formatting"),
            ("000", "000", "000", "000", "Formatting")], 1):
        case = f"private-task-{i}"
        plan["cases"].append({"id": case, "category": category, "family": f"hidden-{i}",
                              "suite": "regression" if i <= 2 else "capability"})
        for arm, passed, critical, source in (("baseline", a, critical_a, "110"),
                                               ("candidate", b, critical_b, "011")):
            for r in range(3):
                indexed[arm, case, r + 1] = {
                    "passed": passed[r] == "1", "critical": critical[r] == "1",
                    "config_digest": "private-digest",
                    "checks": {"internal-tool": passed[r] == "1", "internal-source": source[r] == "1"},
                }
    return plan, indexed


class PairedDetailsTests(unittest.TestCase):
    def assertCounts(self, row, both, baseline, candidate, neither):
        expected = {"both": both, "baseline_only": baseline, "candidate_only": candidate, "neither": neither}
        self.assertEqual(row["total"], sum(expected.values()))
        self.assertEqual({key: row[key] for key in expected}, expected)

    def test_task_partitions_and_intermittent_failures(self):
        data = breakdown(*sample())
        self.assertCounts(data["overall"], 1, 1, 1, 2)
        self.assertEqual(data["overall"]["baseline"], {"partial": 1, "zero": 2})
        self.assertEqual(data["overall"]["candidate"], {"partial": 2, "zero": 1})
        suites = {row["label"]: row for row in data["suites"]}
        self.assertCounts(suites["Regression"], 1, 1, 0, 0)
        self.assertCounts(suites["Capability"], 0, 0, 1, 2)
        categories = {row["label"]: row for row in data["categories"]}
        self.assertCounts(categories["Lookup"], 1, 0, 1, 0)
        self.assertCounts(categories["Uncategorized"], 0, 1, 0, 0)
        self.assertCounts(categories["Formatting"], 0, 0, 0, 2)
        for private in ("private-task", "hidden-", "internal-", "private-digest"):
            self.assertNotIn(private, json.dumps(data))

    def test_diagnostics_count_passes_but_incidents_count_events_by_repeat(self):
        data = breakdown(*sample())
        self.assertCounts(data["failed_attempts"], 3, 4, 3, 5)
        self.assertCounts(data["critical_attempts"], 2, 1, 2, 10)
        self.assertCounts(data["checks"][0], 5, 3, 4, 3)
        self.assertCounts(data["checks"][1], 5, 5, 5, 0)

    def test_private_case_rows_distinguish_failures_and_checks(self):
        rows = development_cases(*sample())
        self.assertEqual([r["outcome"] for r in rows],
                         ["both", "baseline_only", "candidate_only", "neither", "neither"])
        self.assertEqual(rows[3]["case"], "private-task-4")
        self.assertEqual(rows[3]["baseline"], {"passed": 2, "failed_attempts": [2], "critical_attempts": [2],
                                               "failed_checks": {"internal-tool": [2], "internal-source": [3]}})
        self.assertEqual(rows[3]["candidate"]["failed_attempts"], [1])
        self.assertEqual(rows[0]["candidate"]["critical_attempts"], [1, 2])
        self.assertNotIn("internal-tool", rows[0]["candidate"]["failed_checks"])
        self.assertNotIn("hidden-", json.dumps(rows))
        self.assertNotIn("private-digest", json.dumps(rows))

    def test_private_splits_omit_partitions_and_reject_case_export(self):
        plan, indexed = sample()
        for split in ("validation", "holdout", None):
            plan["split"] = split
            data = breakdown(plan, indexed)
            self.assertEqual((data["suites"], data["categories"]), ([], []))
            self.assertNotIn("Lookup", json.dumps(data))
            self.assertCounts(data["overall"], 1, 1, 1, 2)
            with self.assertRaises(ValueError):
                development_cases(plan, indexed)
            with self.assertRaises(ValueError):
                check_outcomes(plan, indexed)

    def test_single_attempt_no_checks_or_categories_with_shuffled_observations(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        for case in plan["cases"]:
            case.pop("category", None)
        plan.update(repeats=1, checks=[])
        schedule = cmp.make_schedule(plan)
        rows = [dict(row, checks={}) for row in cmp.demo_rows(schedule)]
        indexed = cmp.index_results(schedule, reversed(rows))
        data = breakdown(plan, indexed)
        self.assertEqual((data["checks"], data["categories"]), ([], []))
        self.assertEqual(data["overall"]["candidate"]["partial"], 0)
        self.assertEqual(data, breakdown(plan, cmp.index_results(schedule, rows)))
        self.assertTrue(all("category" not in case for case in development_cases(plan, indexed)))


if __name__ == "__main__":
    unittest.main()
