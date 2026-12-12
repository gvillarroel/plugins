"""Exercise the offline adapter with synthetic native report records."""

import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import unittest

from import_harbor import convert, prepare


def fixture():
    plan = {
        "kind": "harness", "baseline": {"value": "codex@1"}, "candidate": {"value": "pi@2"},
        "controls": {"model": "provider/model", "pass_threshold": 0.8, "reward_key": "score"},
        "checks": [{"id": "tool"}], "cases": [{"id": "x", "checksum": "a" * 64}], "repeats": 2,
    }
    runs = [
        dict(case="x", arm=arm, repeat=i, checksum="a" * 64, digest="test", config_digest=arm)
        for i in (1, 2) for arm in ("baseline", "candidate")
    ]
    return {"plan": plan, "runs": runs, "digest": "test"}


def metrics(values):
    if not values:
        return None
    return dict(count=len(values), total=sum(values), average=sum(values) / len(values),
                minimum=min(values), maximum=max(values), stddev=statistics.pstdev(values))


def native_reports(plan):
    controls = plan["controls"]
    reports = {}
    for arm in ("baseline", "candidate"):
        harness = plan[arm]["value"] if plan["kind"] == "harness" else controls["harness"]
        model = plan[arm]["value"] if plan["kind"] == "model" else controls["model"]
        agent, version = harness.rsplit("@", 1)
        trials = []
        for case in plan["cases"]:
            for i in reversed(range(1, plan["repeats"] + 1)):
                score = 0.8 if i == 1 else 0.7
                trials.append({
                    "id": f"private-id-{arm}-{case['id']}-{i}",
                    "taskName": "private-task-" + case["id"], "taskChecksum": "sha256:" + case["checksum"],
                    "agent": agent, "agentVersion": version, "model": model, "skills": [],
                    "reward": score, "rewards": {"score": score}, "passed": i == 1, "error": None,
                    "tokens": {"input": 56, "output": 4, "cachedInput": 15, "total": 60},
                    "costUsd": None, "agentLatencyMs": 1200, "resultPath": "private-path",
                })
        successes = len(plan["cases"])
        reports[arm] = {
            "schemaVersion": 1, "source": "harbor", "harborVersion": "0.18.0", "passThreshold": 0.8, "rewardKey": "score",
            "jobs": [{
                "jobId": arm, "skillProvenance": [], "complete": True, "completenessProblems": [], "harborVersion": "0.18.0",
                "startedAt": "2026-01-02T03:00:00Z",
                "finishedAt": "2026-01-02T03:04:05Z", "trials": trials,
                "summary": {"completedTrials": len(trials), "requestedTrials": len(trials),
                            "passedTrials": successes, "verifierFailedTrials": len(trials) - successes,
                            "erroredTrials": 0, "passRate": successes / len(trials),
                            "reward": metrics([t["reward"] for t in trials]), "costUsd": None,
                            "totalTokens": metrics([60] * len(trials)),
                            "agentLatencyMs": metrics([1200] * len(trials))},
            }],
        }
    return reports


def encode(reports):
    return {arm: json.dumps(value).encode() for arm, value in reports.items()}


def annotate(template):
    template["reviewed_controls"] = True
    for trial in template["trials"]:
        trial.update(repeat=int(trial["trial_id"].split("-")[-1]), critical=False,
                     checks=dict.fromkeys(trial["checks"], True))
    return template


class HarborImportTests(unittest.TestCase):
    def setUp(self):
        self.schedule = fixture()
        self.raw = encode(native_reports(self.schedule["plan"]))
        self.mapping = annotate(prepare(self.schedule, self.raw)[0])

    def test_explicit_pairs_and_private_output(self):
        self.mapping["trials"].reverse()
        rows = convert(self.schedule, self.raw, self.mapping)
        self.assertEqual([row["passed"] for row in rows], [True, True, False, False])
        self.assertEqual(rows[0], dict(self.schedule["runs"][0], passed=True, critical=False,
                                       checks={"tool": True}, cost_usd=None, latency_s=1.2, tokens=60))
        self.assertNotIn("private-", json.dumps(rows))

    def test_missing_usage_stays_unknown(self):
        reports = native_reports(self.schedule["plan"])
        trial = reports["candidate"]["jobs"][0]["trials"][0]
        trial["tokens"].update(total=None, output=None)
        trial["agentLatencyMs"] = None
        reports["candidate"]["jobs"][0]["summary"].update(
            totalTokens=metrics([60]), agentLatencyMs=metrics([1200]))
        raw = encode(reports)
        rows = convert(self.schedule, raw, annotate(prepare(self.schedule, raw)[0]))
        self.assertIsNone(rows[-1]["tokens"])
        self.assertIsNone(rows[-1]["latency_s"])

    def test_model_change_requires_a_fixed_harness(self):
        plan = self.schedule["plan"]
        plan.update(kind="model", baseline={"value": "provider/a"}, candidate={"value": "provider/b"})
        plan["controls"].pop("model")
        plan["controls"]["harness"] = "codex@1"
        reports = native_reports(plan)
        raw = encode(reports)
        self.assertEqual(len(convert(self.schedule, raw, annotate(prepare(self.schedule, raw)[0]))), 4)
        reports["candidate"]["jobs"][0]["trials"][0]["agent"] = "pi"
        with self.assertRaises(ValueError):
            prepare(self.schedule, encode(reports))

    def test_harness_and_model_comparisons_detect_skill_drift(self):
        for kind in ("harness", "model"):
            plan = fixture()["plan"]
            if kind == "model":
                plan.update(kind=kind, baseline={"value": "a"}, candidate={"value": "b"})
                plan["controls"].pop("model")
                plan["controls"]["harness"] = "runner@1"
            schedule = dict(self.schedule, plan=plan)
            reports = native_reports(plan)
            for arm, report in reports.items():
                job = report["jobs"][0]
                names = ["private-a", "private-b"]
                if arm == "candidate":
                    names.reverse()
                job["skillProvenance"] = [dict(name=n, digest="sha256:" + "a"*64) for n in names]
                for trial in job["trials"]:
                    trial["skills"] = names
            prepare(schedule, encode(reports))
            candidate = reports["candidate"]["jobs"][0]
            candidate["skillProvenance"][0]["digest"] = None
            with self.assertRaisesRegex(ValueError, "skills differ across arms"):
                prepare(schedule, encode(reports))
            candidate["trials"][0]["skills"] = []
            with self.assertRaisesRegex(ValueError, "skills differ across repeats"):
                prepare(schedule, encode(reports))
            candidate.pop("skillProvenance")
            with self.assertRaisesRegex(ValueError, "Missing Harbor skill"):
                prepare(schedule, encode(reports))

    def test_bad_evidence_fails_before_mapping(self):
        for level, fields in [
            ("report", {"passThreshold": 0.6, "source": "other", "rewardKey": "other"}),
            ("job", {"complete": False, "jobId": "baseline", "harborVersion": "0.19"}),
            ("summary", {"requestedTrials": 3, "passedTrials": True}),
            ("trial", {"id": "private-id-baseline-x-1", "error": "private-exception", "passed": True,
                       "taskChecksum": "b" * 64, "taskName": "changed", "agent": "codex",
                       "model": "changed", "agentVersion": "1", "reward": True, "costUsd": -1,
                       "agentLatencyMs": float("inf")}),
            ("tokens", {"total": 75, "cachedInput": 60}),
        ]:
            for field, invalid in fields.items():
                reports = native_reports(self.schedule["plan"])
                report = reports["candidate"]
                job = report["jobs"][0]
                trial = job["trials"][0]
                targets = dict(report=report, job=job, summary=job["summary"], trial=trial, tokens=trial["tokens"])
                targets[level][field] = invalid
                with self.subTest(field=field), self.assertRaises(ValueError):
                    prepare(self.schedule, encode(reports))

    def test_native_summary_and_runtime_metadata_must_agree(self):
        for level, field, value in [
            ("report", "harborVersion", "0.19.0"), ("job", "jobId", "UNKNOWN"),
            ("job", "finishedAt", "private-invalid-date"), ("job", "startedAt", "2027-01-01T00:00:00Z"),
            ("summary", "passRate", 1), ("summary", "costUsd", metrics([0, 0])),
            ("summary", "totalTokens", metrics([120])), ("summary", "agentLatencyMs", metrics([0, 2400])),
            ("summary", "reward", metrics([0.2, 0.2])), ("trial", "id", " id "),
        ]:
            reports = native_reports(self.schedule["plan"])
            report = reports["candidate"]
            job = report["jobs"][0]
            targets = dict(report=report, job=job, summary=job["summary"], trial=job["trials"][0])
            targets[level][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError) as caught:
                prepare(self.schedule, encode(reports))
            self.assertNotIn("private-", str(caught.exception))

    def test_incomplete_or_mismatched_review_fails_closed(self):
        template, _ = prepare(self.schedule, self.raw)
        self.assertTrue(all(item["repeat"] is None for item in template["trials"]))
        for update in [{"critical": None}, {"repeat": 1}, {"repeat": False}, {"trial_id": "other"},
                       {"arm": "candidate"}, {"case": "other"}, {"checks": {}}, {"checks": {"tool": 1}}]:
            mapping = annotate(prepare(self.schedule, self.raw)[0])
            mapping["trials"][0].update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                convert(self.schedule, self.raw, mapping)
        with self.assertRaises(ValueError):
            convert(self.schedule, self.raw, dict(self.mapping, reviewed_controls=False))
        with self.assertRaises(ValueError):
            convert(self.schedule, dict(self.raw, candidate=self.raw["candidate"] + b" "), self.mapping)
        self.mapping["trials"].pop()
        with self.assertRaises(ValueError):
            convert(self.schedule, self.raw, self.mapping)

    def test_plugin_cli_round_trip(self):
        from compare_components import make_schedule

        script = Path(__file__).with_name("import_harbor.py")
        path = script.resolve().parents[1] / "assets/examples/plugin.json"
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["controls"].update(harness="codex@1", pass_threshold=0.8, reward_key="score")
        schedule = make_schedule(plan)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "schedule.json").write_text(json.dumps(schedule), encoding="utf-8")
            for arm, raw in encode(native_reports(plan)).items():
                (root / arm).write_bytes(raw)
            base = [sys.executable, str(script), "schedule.json", "baseline", "candidate"]
            template = root / "map.json"
            subprocess.run([*base, "--template", template.name], cwd=root, check=True)
            review = annotate(json.loads(template.read_text(encoding="utf-8")))
            template.write_text(json.dumps(review), encoding="utf-8")
            cmd = [*base, template.name, "--output", "results.jsonl"]
            subprocess.run(cmd, cwd=root, check=True)
            results = (root / "results.jsonl").read_text(encoding="utf-8")
            self.assertEqual(len(results.splitlines()), len(schedule["runs"]))
            self.assertNotIn("private-", results)
            self.assertNotEqual(subprocess.run(cmd, cwd=root, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
