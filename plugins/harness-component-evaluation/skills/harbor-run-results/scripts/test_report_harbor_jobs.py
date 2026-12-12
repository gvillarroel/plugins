#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["harbor==0.18.0"]
# ///
"""Offline tests for pairing, accounting and partial data in Harbor reports."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import unittest

import report_harbor_jobs as reporter


def trial(checksum="abc", version="1", **fields):
    return {
        "taskName": "task", "taskChecksum": checksum, "agent": "runner",
        "agentVersion": version, "model": "model", **fields,
    }


def job(label, *records):
    return {
        "label": label, "trials": records, "_lock": None,
        "summary": dict(passRate=1.0, reward=None, totalTokens=None, agentLatencyMs=None),
    }


class ReporterTests(unittest.TestCase):
    def test_markdown_leads_with_results_and_keeps_audit_details_last(self):
        jobs = []
        for label, passed in (("base", False), ("next", True)):
            sample = trial(passed=passed, reward=int(passed), error=None, trialName="case-a",
                           agentLatencyMs=None, tokens={"total": 42}, costUsd=None)
            run = job(label, sample)
            run.update(summary=reporter.aggregate_trials([sample], 1),
                       breakdowns=reporter.summarize_breakdowns([sample]),
                       jobDirectory=f"/jobs/{label}", complete=True,
                       skillProvenance=[{"name": "test", "digest": "abc123"}])
            jobs.append(run)
        report = dict(title="Results", jobs=jobs, rewardKey="quality", passThreshold=1,
                      generatedAt="2026-01-01", comparison=reporter.validate_comparison(jobs))
        markdown = reporter.render_markdown(report)
        overview, details = markdown.split("## Trial results and resource use")
        self.assertIn("| base | 0 / 1 | 0.0% | 0 | Baseline |", overview)
        self.assertIn("| next | 1 / 1 | 100.0% | 0 | +100.0 pp |", overview)
        self.assertIn("Only observed trials", overview)
        self.assertIn("| next | 0 | 0 | 1 | 0 | 0 |", overview)
        self.assertIn("| task | runner 1 / model | 0/1 | 1/1 | Candidate only |", details)
        self.assertNotIn("runner 1 / model", overview)
        self.assertIn("## Task results", details)
        self.assertIn("## Failures and errors", details)
        audit = details.split("## Evaluation details")[1]
        for item in ("2026-01-01", "quality", "abc123", "/jobs/base", "trial-results"):
            self.assertNotIn(item, overview)
            self.assertIn(item, audit)

        jobs[0].update(complete=False, summary=reporter.aggregate_trials([], 1), trials=[], breakdowns=[])
        report.update(jobs=jobs[:1], comparison=dict(enabled=False, warning=None, deltas=[]))
        partial = reporter.render_markdown(report)
        self.assertIn("Preliminary results", partial)
        self.assertIn("0 / 0 | n/a |", partial)
        for item in ("Change vs baseline", "Failures and errors", "$n/a", "n/a ms"):
            self.assertNotIn(item, partial)

    def test_task_differences_distinguish_shared_misses_flakiness_and_errors(self):
        cases = {
            "shared": ("11", "11"),
            "lookup": ("11", "10"),
            "tools": ("00", "11"),
            "mixed": ("10", "01"),
            "blocked": ("11", "1E"),
            "field|<img>": ("00", "00"),
        }
        jobs = []
        for arm, label in enumerate(("base", "other")):
            records = [
                trial(taskName=case, passed=symbol == "1", reward=int(symbol == "1"),
                      error="PRIVATE_EXCEPTION" if symbol == "E" else None,
                      trialName=f"{case}-{index}", id=f"{label}-{case}-{index}",
                      agentLatencyMs=None, tokens={"total": 42}, costUsd=None)
                for case, pair in cases.items() for index, symbol in enumerate(pair[arm])
            ]
            if arm:
                records.reverse()
            run = job(label, *records)
            run.update(summary=reporter.aggregate_trials(records, len(records)),
                       breakdowns=reporter.summarize_breakdowns(records),
                       jobDirectory=f"/jobs/{label}", complete=True, skillProvenance=[])
            jobs.append(run)
        report = dict(title="Results", jobs=jobs, rewardKey="reward", passThreshold=1,
                      generatedAt="2026-01-01", comparison=reporter.validate_comparison(jobs))
        markdown = reporter.render_markdown(report)
        summary, details = markdown.split("## Task differences and failures")
        self.assertIn("| other | 1 | 1 | 1 | 2 | 1 |", summary)
        table, remainder = details.split("## Task results")
        self.assertNotIn("shared", table)
        self.assertIn("| 2/2 | 1/2 | Baseline only |", table)
        self.assertIn("| 0/2 | 2/2 | Candidate only |", table)
        self.assertIn("| 1/2 | 1/2 | Neither |", table)
        self.assertIn("| 2/2 | 1/2 (1 error) | Errors |", table)
        self.assertIn(r"field\|\<img\>", table)
        self.assertIn("Execution error", remainder)
        self.assertIn("Verifier failure", remainder)
        self.assertNotIn("PRIVATE_EXCEPTION", markdown)
        self.assertNotIn("<img>", markdown)

    def test_no_matched_counts_when_identity_or_coverage_is_missing(self):
        for value, complete in (("unknown", True), ("model", False)):
            jobs = [dict(job(label, trial(model=value, passed=True, error=None)), complete=complete)
                    for label in ("base", "candidate")]
            overview, details = reporter.matched_tables(jobs)
            self.assertIn("unavailable", " ".join(overview))
            self.assertEqual(details, [])

    def test_separate_runtime_versions_and_consistent_order(self):
        a = trial(version="1", passed=True, error=None)
        b = trial(version="2", passed=False, error=None)
        jobs = [dict(job("base", a, b), complete=True),
                dict(job("other", dict(b, passed=True), a), complete=True)]
        overview, details = reporter.matched_tables(jobs)
        self.assertIn("| other | 1 | 0 | 1 | 0 | 0 |", overview)
        self.assertIn("runner 2 / model", " ".join(details))
        self.assertNotIn("runner 1 / model", " ".join(details))
        jobs[1]["trials"] = [a, a]
        with self.assertRaisesRegex(ValueError, "Mismatched task"):
            reporter.matched_tables(jobs)

    def test_reused_trial_id_and_partial_resources_do_not_create_comparisons(self):
        jobs = []
        for label in ("left", "right"):
            samples = [
                trial(id="reused", passed=True, reward=1, error=None, trialName="x",
                      agentLatencyMs=5, tokens={"total": 42}, costUsd=None),
                trial(id=label, passed=True, reward=1, error=None, trialName="y", version="2",
                      agentLatencyMs=4, tokens={"total": 50 if label == "left" else None}, costUsd=None),
            ]
            run = job(label, *samples)
            run.update(summary=reporter.aggregate_trials(samples, 2),
                       breakdowns=reporter.summarize_breakdowns(samples),
                       jobDirectory=f"/jobs/{label}", complete=True, skillProvenance=[])
            jobs.append(run)
        self.assertEqual([row["agentVersion"] for row in jobs[0]["breakdowns"]], ["1", "2"])
        compare = reporter.validate_comparison(jobs)
        self.assertIsNone(compare["deltas"][0]["averageTotalTokensDelta"])
        self.assertEqual(compare["deltas"][0]["averageAgentLatencyMsDelta"], 0.0)
        md = reporter.render_markdown(dict(
            title="Results", jobs=jobs, rewardKey="reward", passThreshold=1,
            generatedAt="2026-01-01", comparison=compare,
        ))
        self.assertIn("share trial identities", md)
        self.assertIn("| right | n/a | n/a | n/a | n/a | n/a |", md)
        self.assertIn("42.0 (1/2)", md)

    def test_exact_pairs_robust_to_order_and_treatment(self):
        result = reporter.validate_comparison([
            job("base", trial("a", "1"), trial("b", "2")),
            job("candidate", trial("b", "2", skills=["new"]), trial("a", "1")),
        ])
        self.assertEqual(result["fairnessBasis"], "trial-results")

    def test_same_marginal_sets_do_not_prove_matched_attempts(self):
        pairs = [
            ([trial("a", "1"), trial("b", "2")], [trial("a", "2"), trial("b", "1")]),
            ([trial("a"), trial("a"), trial("b")], [trial("a"), trial("b"), trial("b")]),
            ([trial(taskName="x|y", agent="z")], [trial(taskName="x", agent="y|z")]),
        ]
        for original, changed in pairs:
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "not comparable"):
                reporter.validate_comparison([job("base", *original), job("candidate", *changed)])

    def test_invalid_usage_stops_before_aggregation(self):
        for usage in [(10, 11, 5, 0), (10, 2, -1, 0), (10, 2, 1, -0.1)]:
            record = SimpleNamespace(
                verifier_result=None, exception_info=None, compute_token_cost_totals=lambda: usage
            )
            with self.subTest(usage=usage), self.assertRaisesRegex(ValueError, "negative|exceeds"):
                reporter.trial_record(
                    record, result_path=Path("result.json"), reward_key="reward", pass_threshold=1
                )

    def test_missing_duration_is_unknown_and_invalid_durations_fail(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        timing = SimpleNamespace(started_at=start, finished_at=None)
        self.assertIsNone(reporter.duration_ms(timing))
        timing.finished_at = start + timedelta(milliseconds=30)
        self.assertEqual(reporter.duration_ms(timing), 30)
        for invalid in (start - timedelta(seconds=1), start.replace(tzinfo=None)):
            timing.finished_at = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                reporter.duration_ms(timing)


if __name__ == "__main__":
    unittest.main()
