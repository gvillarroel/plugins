#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["harbor==0.18.0"]
# ///
"""Offline tests for pairing, accounting and partial data in Harbor reports."""

from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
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


class NativeArtifactTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "config.json").write_text("{}", encoding="utf-8")
        self.now = "2026-12-12T12:00:00Z"
        self.job = dict(id=str(uuid4()), started_at=self.now, finished_at=self.now,
                        n_total_trials=1, stats=dict(n_completed_trials=1))
        self.record = dict(
            id=str(uuid4()), task_name="sample", task_checksum="a" * 64,
            trial_name="sample-1", trial_uri="file:///sample", task_id=dict(path="sample"),
            config=dict(task=dict(path="sample"), job_id=self.job["id"]),
            agent_info=dict(name="runner", version="1", model_info=dict(name="model")),
            verifier_result=dict(rewards=dict(reward=1)),
            step_results=[
                dict(step_name="one", agent_result=dict(n_input_tokens=10, n_output_tokens=5,
                                                         n_cache_tokens=3, cost_usd=0.2)),
                dict(step_name="two", agent_result=dict(n_input_tokens=4, n_output_tokens=0)),
            ],
        )

    def load(self, embedded=False):
        if embedded:
            self.job["trial_results"] = [self.record]
        else:
            (self.root / "trial").mkdir(exist_ok=True)
            (self.root / "trial/result.json").write_text(json.dumps(self.record), encoding="utf-8")
        (self.root / "result.json").write_text(json.dumps(self.job), encoding="utf-8")
        return reporter.load_job(self.root, reward_key="reward", pass_threshold=1, allow_incomplete=False)

    def test_missing_job_name_uses_stable_directory_label(self):
        self.assertEqual(self.load()["label"], self.root.name)
        (self.root / "config.json").write_text('{"job_name":"frozen-job"}', encoding="utf-8")
        self.assertEqual(self.load()["label"], "frozen-job")

    def test_partial_step_totals_preserve_only_complete_fields(self):
        job = self.load()
        self.assertEqual(job["trials"][0]["tokens"], dict(input=14, output=5, cachedInput=None, total=19))
        self.assertIsNone(job["summary"]["costUsd"])
        del self.record["step_results"][1]["agent_result"]
        job = self.load()
        self.assertIsNone(job["summary"]["totalTokens"])
        self.assertEqual(job["summary"]["passedTrials"], 1)

    def test_step_error_precludes_success_without_exposing_exception(self):
        self.record["step_results"][0]["exception_info"] = dict(
            exception_type="Error", exception_message="private", exception_traceback="private",
            occurred_at=self.now)
        job = self.load(embedded=True)
        self.assertEqual(job["summary"]["erroredTrials"], 1)
        self.assertEqual(job["summary"]["passedTrials"], 0)
        self.assertNotIn("private", json.dumps(job))

    def test_trial_exception_text_stays_in_original_artifact(self):
        self.record["exception_info"] = dict(
            exception_type="PRIVATE_TYPE", exception_message="PRIVATE_MESSAGE",
            exception_traceback="PRIVATE_TRACE", occurred_at=self.now)
        self.job["stats"]["n_errored_trials"] = 1
        result = self.load()
        self.assertEqual(result["summary"]["erroredTrials"], 1)
        self.assertEqual(result["summary"]["passedTrials"], 0)
        self.assertNotIn("PRIVATE_", json.dumps(result))
        self.assertIn("PRIVATE_MESSAGE", (self.root / "trial/result.json").read_text(encoding="utf-8"))

    def test_cli_schema_error_omits_native_input(self):
        self.job["id"] = "PRIVATE_INVALID_ID"
        (self.root / "result.json").write_text(json.dumps(self.job), encoding="utf-8")
        result = subprocess.run([sys.executable, "-X", "utf8", reporter.__file__, self.root],
                                cwd=self.root, capture_output=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid Harbor artifact", result.stderr)
        self.assertNotIn("PRIVATE_INVALID_ID", result.stdout + result.stderr)
        self.assertFalse((self.root / "harbor-report").exists())

    def test_job_counts_are_native_integers_and_agree_with_exceptions(self):
        for key in ("n_total_trials", "n_completed_trials", "n_running_trials", "n_pending_trials",
                    "n_errored_trials", "n_cancelled_trials", "n_retries"):
            target = self.job if key == "n_total_trials" else self.job["stats"]
            original = target.get(key, 0)
            for value in (True, "1", 1.0, -1):
                target[key] = value
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "integer"):
                    self.load()
            target[key] = original
        self.job["stats"] = dict(n_trials=1, n_errors=0)
        self.assertTrue(self.load()["complete"])
        self.job["stats"]["n_completed_trials"] = 2
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.load()
        self.job["stats"] = dict(n_completed_trials=1, n_errored_trials=1)
        with self.assertRaisesRegex(ValueError, "n_errored_trials"):
            self.load()
        partial = reporter.load_job(self.root, reward_key="reward", pass_threshold=1, allow_incomplete=True)
        self.assertFalse(partial["complete"])

    def test_job_clock_and_empty_job(self):
        for end in ("2026-12-12T11:59:59Z", "2026-12-12T12:01:00"):
            with self.subTest(end=end), self.assertRaisesRegex(ValueError, "before|timezone"):
                reporter.parse_job_result(dict(self.job, finished_at=end))
        empty = reporter.parse_job_result(dict(self.job, n_total_trials=0, stats=dict(n_completed_trials=0)))
        self.assertIn("job contains no trial results", reporter.completeness_problems(empty, 0))

    def test_embedded_and_child_trials_must_agree_independently_of_order(self):
        other = dict(self.record, id=str(uuid4()), trial_name="sample-2")
        self.job.update(trial_results=[self.record, other], n_total_trials=2, stats=dict(n_completed_trials=2))
        (self.root / "another").mkdir()
        (self.root / "another/result.json").write_text(json.dumps(other), encoding="utf-8")
        self.assertEqual(self.load()["summary"]["passedTrials"], 2)
        other["verifier_result"] = dict(rewards=dict(reward=0))
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.load()

    def test_partial_step_timing_cannot_be_filled_from_whole_trial(self):
        timing = dict(started_at=self.now, finished_at="2026-12-12T12:00:01Z")
        self.record["agent_execution"] = timing
        self.record["step_results"][0]["agent_execution"] = timing
        self.assertIsNone(self.load()["summary"]["agentLatencyMs"])
        self.record["step_results"][1]["agent_execution"] = timing
        self.assertEqual(self.load()["summary"]["agentLatencyMs"]["total"], 2000)
        del self.record["step_results"]
        self.assertEqual(self.load()["summary"]["agentLatencyMs"]["total"], 1000)

    def test_missing_or_unrelated_trial_identity(self):
        self.record["config"]["job_id"] = str(uuid4())
        with self.assertRaisesRegex(ValueError, "different job"):
            self.load(embedded=True)
        del self.record["id"]
        with self.assertRaisesRegex(ValueError, "trial ID missing"):
            self.load(embedded=True)

    def test_bad_step_usage_cannot_be_hidden_by_other_steps(self):
        for bad in (-1, True, "4", 0.5):
            self.record["step_results"][1]["agent_result"]["n_input_tokens"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.load()
        self.record["step_results"][1]["agent_result"].update(n_input_tokens=4, n_cache_tokens=5)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.load()

    def test_duplicate_fields_are_rejected_before_parsing(self):
        path = self.root / "result.json"
        path.write_text('{"rewards":{"score":0,"score":1}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate field"):
            reporter.read_json(path)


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
        self.assertIsNone(compare["deltas"][0]["averageAgentLatencyMsDelta"])
        self.assertIsNone(compare["deltas"][0]["passRateDelta"])
        md = reporter.render_markdown(dict(
            title="Results", jobs=jobs, rewardKey="reward", passThreshold=1,
            generatedAt="2026-01-01", comparison=compare,
        ))
        self.assertIn("share trial identities", md)
        self.assertIn("| right | n/a | n/a | n/a | n/a | n/a |", md)
        self.assertIn("42.0 (1/2)", md)
        self.assertNotIn("+0.0 pp", md)
        jobs[1]["trials"][0]["id"] = "distinct"
        valid = reporter.validate_comparison(jobs)["deltas"][0]
        self.assertIsNone(valid["averageTotalTokensDelta"])
        self.assertEqual(valid["averageAgentLatencyMsDelta"], 0.0)
        self.assertEqual(valid["passRateDelta"], 0.0)

    def test_unavailable_pairs_have_no_deltas_and_do_not_hide_other_candidates(self):
        base = dict(job("base", trial(id="a", passed=True, error=None)), complete=True, jobId="first")
        partial = dict(job("partial", trial(id="b", passed=False, error=None)), complete=False, jobId="second")
        reused = dict(job("reused", trial(id="c", passed=True, error=None)), complete=True, jobId="first")
        fresh = dict(job("fresh", trial(id="d", passed=True, error=None)), complete=True, jobId="third")
        jobs = [base, partial, reused, fresh]
        deltas = reporter.validate_comparison(jobs)["deltas"]
        for delta in deltas[:2]:
            self.assertTrue(delta["unavailableReason"])
            self.assertIsNone(delta["passRateDelta"])
        self.assertEqual(deltas[2]["passRateDelta"], 0)
        overview, _ = reporter.matched_tables(jobs)
        self.assertIn("| fresh | 1 | 0 | 0 | 0 | 0 |", overview)
        self.assertIn("share a job identity", " ".join(overview))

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
                verifier_result=None, exception_info=None, step_results=None, compute_token_cost_totals=lambda: usage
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
