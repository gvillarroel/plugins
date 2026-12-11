"""Regression checks for the strict knowledge-study report consolidator."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree


spec = importlib.util.spec_from_file_location(
    "knowledge_reports", Path(__file__).with_name("consolidate_harbor_reports.py")
)
reports = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reports)


def job(index: int) -> dict:
    return {
        "jobId": f"private-job-{index}",
        "label": f"private-label-{index}",
        "complete": True,
        "completenessProblems": [],
        "startedAt": "2026-08-01T00:00:00Z",
        "finishedAt": "2026-08-01T00:00:10Z",
        "summary": {
            "requestedTrials": 2,
            "completedTrials": 2,
            "passedTrials": 1,
            "verifierFailedTrials": 1,
            "erroredTrials": 0,
            "passRate": 0.5,
            "reward": {"count": 2, "total": 1.0, "average": 0.5},
            "totalTokens": {"count": 2, "total": 16, "average": 8},
            "costUsd": {"count": 2, "total": 0.02, "average": 0.01},
            "agentLatencyMs": {"count": 2, "total": 600, "average": 300},
        },
        "trials": [
            {
                "id": f"private-id-{index}-{attempt}",
                "trialName": f"private-name-{attempt}",
                "reward": reward,
                "rewards": {"private-score": reward},
                "passed": attempt == 0,
                "tokens": {"input": 6, "cachedInput": 1, "output": 2, "total": 8},
                "costUsd": 0.01,
                "agentLatencyMs": 300,
            }
            for attempt, reward in enumerate((0.75, 0.25))
        ],
    }


def source(*jobs: dict) -> dict:
    return {
        "schemaVersion": 1,
        "source": "harbor",
        "title": "private-title",
        "generatedAt": "2026-08-01T00:01:00Z",
        "rewardKey": "private-score",
        "passThreshold": 0.75,
        "comparison": {"enabled": False},
        "jobs": list(jobs),
    }


def consolidate(*inputs: dict) -> dict:
    with TemporaryDirectory() as scratch:
        sources = []
        for index, value in enumerate(inputs):
            path = Path(scratch) / f"report-{index}.json"
            path.write_text(json.dumps(value), encoding="utf-8")
            sources.append(reports.read_report(path, index))
        return reports.build_report(
            sources, title="Comparison", baseline_selector=None, generated_at=None
        )


class KnowledgeReportTests(unittest.TestCase):
    def test_gate_mismatch_fails_even_if_counts_and_averages_match(self) -> None:
        value = source(job(1))
        value["passThreshold"] = 0.8
        with self.assertRaisesRegex(reports.ReportError, "passThreshold"):
            consolidate(value)
        value["passThreshold"] = 0.25
        with self.assertRaisesRegex(reports.ReportError, "passThreshold"):
            consolidate(value)

    def test_native_reward_key_must_match_the_aggregate_input(self) -> None:
        value = source(job(1))
        value["jobs"][0]["trials"][0]["rewards"]["private-score"] = 0.9
        with self.assertRaisesRegex(reports.ReportError, "rewardKey") as caught:
            consolidate(value)
        self.assertNotIn("private-", str(caught.exception))

    def test_duplicate_native_identities_do_not_inflate_sample_size(self) -> None:
        for name in ("id", "trialName"):
            with self.subTest(name=name):
                data = job(1)
                data["trials"][1][name] = data["trials"][0][name]
                with self.assertRaisesRegex(reports.ReportError, "duplicate"):
                    consolidate(source(data))
        data = job(2)
        data["jobId"] = job(1)["jobId"]
        with self.assertRaisesRegex(reports.ReportError, "duplicate"):
            consolidate(source(job(1)), source(data))

    def test_errors_override_passing_rewards_and_preserve_redaction(self) -> None:
        data = job(1)
        data["trials"][0].update(error="private-exception", passed=False)
        data["summary"].update(erroredTrials=1, passedTrials=0, passRate=0)
        report = consolidate(source(data))
        self.assertEqual(report["runs"][0]["passRate"], 0)
        for payload in reports.output_payloads(report).values():
            self.assertNotIn(b"private-", payload)

    def test_legacy_trials_can_omit_optional_native_metadata(self) -> None:
        value = source(job(1))
        del value["passThreshold"], value["rewardKey"]
        for trial in value["jobs"][0]["trials"]:
            del trial["rewards"], trial["id"], trial["trialName"]
        self.assertEqual(consolidate(value)["runs"][0]["passedTrials"], 1)

    def test_all_chart_panels_fit_above_the_footer_at_capacity(self) -> None:
        for count in (1, 6, reports.MAX_RUNS):
            report = consolidate(source(*(job(i) for i in range(count))))
            for name, payload in reports.output_payloads(report).items():
                if not name.endswith(".svg"):
                    continue
                with self.subTest(count=count, name=name):
                    root = ElementTree.fromstring(payload)
                    footer_y = float(root[-1].attrib["y"])
                    for panel in root.findall(".//*[@class='panel']"):
                        bottom = float(panel.attrib["y"]) + float(panel.attrib["height"])
                        self.assertLessEqual(bottom + 20, footer_y)


if __name__ == "__main__":
    unittest.main()
