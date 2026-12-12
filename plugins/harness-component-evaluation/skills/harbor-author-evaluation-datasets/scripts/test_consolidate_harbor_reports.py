#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///

"""Black-box regression tests for the Harbor aggregate report consolidator."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


SCRIPT = Path(__file__).with_name("consolidate_harbor_reports.py")
OUTPUT_FILES = {
    "comparison-report.json",
    "comparison-report.md",
    "quality-comparison.svg",
    "resource-comparison.svg",
    "efficiency-frontier.svg",
}


def metric(count: int, total: float) -> dict[str, float | int]:
    return {"count": count, "total": total, "average": total / count}


def report(label: str = "baseline") -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "source": "harbor",
        "title": "Harbor Final Evaluation Report",
        "generatedAt": "2026-09-02T19:00:00+00:00",
        "comparison": {
            "enabled": True,
            "fairnessBasis": "same frozen task and runtime contract",
            "warning": None,
        },
        "jobs": [
            {
                "jobId": f"job-{label}",
                "label": label,
                "complete": True,
                # Native harbor-run-results reports can contain naive job timestamps.
                "startedAt": "2026-09-02T18:00:00",
                "finishedAt": "2026-09-02T18:01:00",
                "summary": {
                    "requestedTrials": 2,
                    "completedTrials": 2,
                    "passedTrials": 1,
                    "verifierFailedTrials": 1,
                    "erroredTrials": 0,
                    "passRate": 0.5,
                    "reward": metric(2, 1.0),
                    "totalTokens": metric(2, 360.0),
                    "agentLatencyMs": metric(2, 3000.0),
                    "costUsd": metric(2, 0.3),
                },
                "trials": [
                    {
                        "trialName": "SEALED-TASK-NAME-MUST-NOT-LEAK",
                        "taskName": "SEALED-TASK-NAME-MUST-NOT-LEAK",
                        "resultPath": "C:/private/SEALED-PATH-MUST-NOT-LEAK/result.json",
                        "prompt": "SEALED-PROMPT-MUST-NOT-LEAK",
                        "answer": "SEALED-ANSWER-MUST-NOT-LEAK",
                        "tokens": {
                            "input": 100,
                            "cachedInput": 40,
                            "output": 20,
                            "total": 120,
                            "reasoning": 5,
                        },
                    },
                    {
                        "trialName": "SEALED-SECOND-TASK-MUST-NOT-LEAK",
                        "tokens": {
                            "input": 200,
                            "cachedInput": 50,
                            "output": 40,
                            "total": 240,
                            "reasoning": 7,
                        },
                    },
                ],
            }
        ],
    }


def native_comparison() -> dict[str, Any]:
    source = report("left")
    source["comparison"]["fairnessBasis"] = "lock-and-trial-results"
    source.update(rewardKey="reward", passThreshold=1)
    source["jobs"].append(report("right")["jobs"][0])
    cases = [("11", "11"), ("11", "01"), ("11", "00"), ("00", "11"), ("10", "01"), ("11", "E0")]
    for arm, job in enumerate(source["jobs"]):
        trials = [
            dict(id=f"SEALED-{arm}-{index}-{attempt}", taskName=f"SEALED-task-{index}",
                 taskChecksum=f"SEALED-checksum-{index}", agent="SEALED-agent", agentVersion="v1",
                 model="SEALED-model", passed=flag == "1", reward=int(flag == "1"),
                 error="SEALED-error" if flag == "E" else None)
            for index, pair in enumerate(cases) for attempt, flag in enumerate(pair[arm])
        ]
        job["trials"] = list(reversed(trials)) if arm else trials
        n = len(trials)
        passed = sum(trial["passed"] for trial in trials)
        errors = sum(trial["error"] is not None for trial in trials)
        job["summary"] = dict(requestedTrials=n, completedTrials=n, passedTrials=passed,
                              verifierFailedTrials=n-passed-errors, erroredTrials=errors,
                              passRate=passed/n, reward=metric(n, passed))
    return source


def write_json(path: Path, value: Any, *, allow_nan: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, allow_nan=allow_nan) + "\n", encoding="utf-8"
    )


class ConsolidatorTests(unittest.TestCase):
    maxDiff = None

    def test_native_case_counts_recompute_against_selected_baseline_and_remain_private(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "final-report.json"
            write_json(path, native_comparison())
            other = native_comparison()
            other["jobs"] = [other["jobs"][0]]
            other["jobs"][0].update(label="unpaired", jobId="unpaired")
            write_json(root / "other.json", other)
            for baseline, other_label, a, b in (("left", "right", 2, 1), ("right", "left", 1, 2)):
                output = root / baseline
                result = self.run_cli([root / "other.json", path], output, "--baseline", baseline)
                self.assertEqual(result.returncode, 0, result.stderr)
                for filename in OUTPUT_FILES:
                    self.assertNotIn(b"SEALED-", (output / filename).read_bytes())
                    if filename.endswith((".md", ".svg")):
                        display = (output / filename).read_text(encoding="utf-8").lower()
                        for term in ("winner", "higher quality", "better", "worse", "recommend",
                                     "promote", "reject", "n/as ", "correctness first"):
                            self.assertNotIn(term, display)
                md = (output / "comparison-report.md").read_text(encoding="utf-8")
                overview, _ = md.split("## Reward and resource use")
                self.assertIn("## Matched task outcomes", overview)
                self.assertIn(f"| {other_label} | 1 | {a} | {b} | 1 | 1 |", overview)
                self.assertIn("| unpaired | n/a | n/a | n/a | n/a | n/a |", overview)
                data = json.loads((output / "comparison-report.json").read_bytes())
                self.assertEqual(list(data["matchedTasks"].values()), [
                    dict(both=1, baselineOnly=a, candidateOnly=b, neither=1, errors=1),
                ])

    def test_unmatched_or_incomplete_trials_never_produce_case_counts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index, variant in enumerate(("model", "agentVersion", "taskChecksum", "unknown",
                                             "missing", "partial", "disabled", "attempts", "threshold", "reused")):
                source = native_comparison()
                right = source["jobs"][1]
                trials = right["trials"]
                if variant == "missing":
                    del trials[0]["error"]
                elif variant == "partial":
                    right["complete"] = False
                elif variant == "disabled":
                    source["comparison"]["enabled"] = False
                elif variant == "threshold":
                    del source["passThreshold"]
                elif variant == "reused":
                    trials[0]["id"] = source["jobs"][0]["trials"][0]["id"]
                elif variant == "attempts":
                    for key in ("taskName", "taskChecksum"):
                        trials[0][key] = trials[2][key]
                elif variant == "unknown":
                    for job in source["jobs"]:
                        for trial in job["trials"]:
                            trial["model"] = "unknown"
                else:
                    trials[0][variant] = "different"
                with self.subTest(variant=variant):
                    path = root / "input.json"
                    output = root / str(index)
                    write_json(path, source)
                    result = self.run_cli([path], output)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    data = json.loads((output / "comparison-report.json").read_bytes())
                    self.assertEqual(data["matchedTasks"], {})
                    md = (output / "comparison-report.md").read_text(encoding="utf-8")
                    self.assertNotIn("## Matched task outcomes", md)
                    self.assertIn("Matched counts require complete results", md)

    def test_incomplete_reward_coverage_does_not_produce_reward_deltas(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "final-report.json"
            source = report()
            other = report("other")["jobs"][0]
            other["summary"]["reward"] = metric(1, 1.0)
            source["jobs"].append(other)
            write_json(path, source)
            output = root / "comparison"
            result = self.run_cli([path], output)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads((output / "comparison-report.json").read_bytes())
            metrics = data["deltas"][0]["metrics"]
            self.assertIsNone(metrics["averageReward"]["absolute"])
            self.assertEqual(metrics["tokensPerTrial"]["absolute"], 0.0)

    def test_standard_pair_uses_colorset1_and_neutral_differences(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = report()
            data["jobs"].append(report("candidate")["jobs"][0])
            path = root / "final-report.json"
            write_json(path, data)
            output = root / "comparison"
            run = self.run_cli([path], output)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads((output / "comparison-report.json").read_bytes())
            self.assertEqual(result["schemaVersion"], 2)
            for metric in result["deltas"][0]["metrics"].values():
                self.assertEqual(set(metric), {"absolute", "percent"})
            palette = Path(__file__).resolve().parents[1] / "assets/palettes/colorsets.json"
            allowed = set(json.loads(palette.read_bytes())["colorsets"]["colorset1"]["allowed"])
            import re
            for chart in output.glob("*.svg"):
                self.assertEqual(ET.parse(chart).getroot().get("data-colorset"), "colorset1")
                colors = set(re.findall(r"#[0-9a-f]{6}", chart.read_text(encoding="utf-8")))
                self.assertTrue(colors)
                self.assertFalse(colors - allowed)

    def test_markdown_opens_with_outcomes_and_defers_charts_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = report()
            alternative = report("alternative")["jobs"][0]
            alternative["summary"].update(passedTrials=2, verifierFailedTrials=0, passRate=1.0)
            source["jobs"].append(alternative)
            path = root / "final-report.json"
            write_json(path, source)
            output = root / "comparison"
            result = self.run_cli([path], output, "--baseline", "alternative")
            self.assertEqual(result.returncode, 0, result.stderr)
            markdown = (output / "comparison-report.md").read_text(encoding="utf-8")
            overview, rest = markdown.split("## Reward and resource use")
            self.assertIn("| baseline | 1 / 2 | 50.0% | 0 | -50.0 pp |", overview)
            self.assertIn("| alternative | 2 / 2 | 100.0% | 0 | Baseline |", overview)
            self.assertIn("### Token usage", rest)
            self.assertIn("### Changes from alternative", rest)
            evidence = rest.split("## Supporting evidence")[1]
            for item in ("SHA-256", "2026-09-02", *(name for name in OUTPUT_FILES if name.endswith(".svg"))):
                self.assertNotIn(item, overview)
                self.assertIn(item, evidence)

            source["jobs"] = [alternative]
            alternative.update(complete=False)
            alternative["summary"]["requestedTrials"] = 3
            write_json(path, source)
            result = self.run_cli([path], root / "partial")
            self.assertEqual(result.returncode, 0, result.stderr)
            partial = (root / "partial" / "comparison-report.md").read_text(encoding="utf-8")
            self.assertIn("Preliminary results", partial)
            self.assertIn("alternative (incomplete)", partial)
            self.assertNotIn("Change vs baseline", partial)
            self.assertNotIn("### Changes from", partial)

    def test_filled_report_marks_are_opaque_borderless_and_categories_are_unique(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = report()
            source["jobs"] = [report(f"run-{index}")["jobs"][0] for index in range(24)]
            path = root / "final-report.json"
            write_json(path, source)
            output = root / "comparison"
            result = self.run_cli([path], output)
            self.assertEqual(result.returncode, 0, result.stderr)
            svg = ET.fromstring((output / "efficiency-frontier.svg").read_text(encoding="utf-8"))
            circles = list(svg.iter("{http://www.w3.org/2000/svg}circle"))
            self.assertEqual(svg.get("data-colorset"), "colorset2")
            self.assertEqual(len({node.get("fill") for node in circles}), 24)
            for node in circles:
                self.assertNotEqual(node.get("fill"), "none")
                self.assertIn(node.get("stroke", "none"), {"none", "transparent"})
                self.assertEqual(node.get("fill-opacity", "1"), "1")
            text = (output / "efficiency-frontier.svg").read_text(encoding="utf-8")
            self.assertIn("Direct labels identify frontier points and the baseline", text)
            self.assertIn("stroke: none", text)
            for name in OUTPUT_FILES:
                if name.endswith(".svg"):
                    root_svg = ET.parse(output / name).getroot()
                    for panel in root_svg.findall(".//{http://www.w3.org/2000/svg}rect[@class='panel']"):
                        bottom = float(panel.get("y")) + float(panel.get("height"))
                        self.assertLess(bottom, float(root_svg.get("height")) - 34, name)

    def test_signed_reward_bars_extend_from_the_same_zero(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = report()
            source["jobs"].append(report("candidate")["jobs"][0])
            source["jobs"][0]["summary"]["reward"] = metric(2, -1.0)
            path = root / "final-report.json"
            write_json(path, source)
            result = self.run_cli([path], root / "comparison")
            self.assertEqual(result.returncode, 0, result.stderr)
            svg = ET.parse(root / "comparison" / "quality-comparison.svg").getroot()
            bars = [
                rect for rect in svg.iter("{http://www.w3.org/2000/svg}rect")
                if rect.get("height") == "24" and float(rect.get("x")) >= 752
                and rect.get("fill") != "#e7e7e7"
            ]
            self.assertEqual(len(bars), 2)
            negative, positive = bars
            self.assertGreater(float(negative.get("width")), 0)
            self.assertEqual(negative.get("width"), positive.get("width"))
            self.assertEqual(
                float(negative.get("x")) + float(negative.get("width")), float(positive.get("x"))
            )

    def test_category_capacity_rejects_reports_beyond_the_supported_run_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = report()
            source["jobs"] = [report(f"run-{index}")["jobs"][0] for index in range(25)]
            path = root / "final-report.json"
            write_json(path, source)
            output = root / "comparison"
            result = self.run_cli([path], output)
            self.assertEqual(result.returncode, 2)
            self.assertIn("at most 24 runs", result.stderr)
            self.assertFalse(output.exists())

    def run_cli(
        self, reports: list[Path], output: Path, *arguments: object
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                *(str(path) for path in reports),
                "--output-dir",
                str(output),
                "--generated-at",
                "2026-09-02T20:00:00+00:00",
                *(str(value) for value in arguments),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_outputs_are_deterministic_redacted_and_accessible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            baseline_path = root / "PRIVATE-SOURCE-PATH-A" / "final-report.json"
            candidate_path = root / "PRIVATE-SOURCE-PATH-B" / "final-report.json"
            write_json(baseline_path, report())
            write_json(candidate_path, report("candidate <script>alert(1)</script>"))

            output_a = root / "comparison-a"
            output_b = root / "comparison-b"
            first = self.run_cli([baseline_path, candidate_path], output_a)
            second = self.run_cli([baseline_path, candidate_path], output_b)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(
                {path.name for path in output_a.iterdir() if path.is_file()},
                OUTPUT_FILES,
            )
            for name in OUTPUT_FILES:
                self.assertEqual(
                    (output_a / name).read_bytes(), (output_b / name).read_bytes()
                )

            combined = b"\n".join(
                (output_a / name).read_bytes() for name in sorted(OUTPUT_FILES)
            ).decode("utf-8")
            for secret in (
                "SEALED-TASK-NAME-MUST-NOT-LEAK",
                "SEALED-SECOND-TASK-MUST-NOT-LEAK",
                "SEALED-PATH-MUST-NOT-LEAK",
                "SEALED-PROMPT-MUST-NOT-LEAK",
                "SEALED-ANSWER-MUST-NOT-LEAK",
                "PRIVATE-SOURCE-PATH-A",
                "PRIVATE-SOURCE-PATH-B",
            ):
                self.assertNotIn(secret, combined)

            normalized = json.loads(
                (output_a / "comparison-report.json").read_text("utf-8")
            )
            self.assertEqual(
                [source["locator"] for source in normalized["sourceReports"]],
                ["input-1", "input-2"],
            )
            self.assertEqual(normalized["runs"][0]["tokens"]["input"]["total"], 300)
            self.assertEqual(normalized["runs"][0]["tokens"]["cache"]["total"], 90)
            self.assertEqual(normalized["runs"][0]["tokens"]["total"]["total"], 360)

            markdown = (output_a / "comparison-report.md").read_text("utf-8")
            self.assertNotIn("<script>", markdown)
            self.assertIn(r"\<script\>", markdown)
            self.assertIn("0.500 (2/2)", markdown)

            namespace = "{http://www.w3.org/2000/svg}"
            for name in sorted(OUTPUT_FILES):
                if not name.endswith(".svg"):
                    continue
                svg = ET.parse(output_a / name).getroot()
                self.assertEqual(svg.get("role"), "img")
                self.assertEqual(svg.get("aria-labelledby"), "chart-title chart-desc")
                self.assertIsNotNone(svg.find(f"{namespace}title"))
                self.assertIsNotNone(svg.find(f"{namespace}desc"))
                self.assertFalse(svg.findall(f".//{namespace}script"))
                self.assertFalse(svg.findall(f".//{namespace}image"))
                self.assertFalse(svg.findall(f".//{namespace}foreignObject"))
                for element in svg.iter():
                    for attribute, value in element.attrib.items():
                        if attribute.endswith("href"):
                            self.assertTrue(value.startswith("#"), value)

    def test_invalid_accounting_and_timestamps_fail_closed(self) -> None:
        mutations: list[tuple[str, Any, str]] = []

        cached = report()
        for trial in cached["jobs"][0]["trials"]:
            trial["tokens"]["cachedInput"] = 1000
        mutations.append(("cached", cached, "cached input exceeds total input tokens"))

        hidden_overage = report()
        hidden_overage["jobs"][0]["trials"][0]["tokens"]["cachedInput"] = 101
        mutations.append(("masked-cache", hidden_overage, "trials[0].tokens cached input exceeds"))

        partial_overage = copy.deepcopy(hidden_overage)
        del partial_overage["jobs"][0]["trials"][1]["tokens"]
        mutations.append(("partial-cache", partial_overage, "trials[0].tokens cached input exceeds"))

        balanced = report()
        balanced["jobs"][0]["trials"][0]["tokens"]["total"] += 1
        balanced["jobs"][0]["trials"][1]["tokens"]["total"] -= 1
        mutations.append(("offsetting-errors", balanced, "trials[0].tokens total tokens must equal"))

        fractional = report()
        fractional["jobs"][0]["trials"][1]["tokens"]["reasoning"] = 0.5
        mutations.append(("fractional", fractional, "tokens.reasoning must be an integer"))

        incomplete = report()
        incomplete["jobs"][0]["summary"]["requestedTrials"] += 1
        mutations.append(("missing-trials", incomplete, "marked complete with missing requested trials"))

        repeated = report()
        for trial in repeated["jobs"][0]["trials"]:
            trial["id"] = "SEALED-TRIAL-ID"
        mutations.append(("duplicate-trial", repeated, "duplicate trial identity"))

        duplicate_job = report()
        renamed = copy.deepcopy(duplicate_job["jobs"][0])
        renamed["label"] = "renamed"
        duplicate_job["jobs"].append(renamed)
        mutations.append(("duplicate-job", duplicate_job, "duplicate job identities"))

        threshold = report()
        threshold["passThreshold"] = 1.0
        threshold["jobs"][0]["trials"][0].update(passed=True, reward=0.9)
        mutations.append(("threshold", threshold, "outcome disagrees with passThreshold"))

        outcomes = report()
        for trial in outcomes["jobs"][0]["trials"]:
            trial.update(passed=True)
        mutations.append(("outcomes", outcomes, "passedTrials disagrees"))

        total = report()
        total["jobs"][0]["summary"]["totalTokens"] = metric(2, 362.0)
        mutations.append(("total", total, "total tokens must equal input plus output"))

        counts = report()
        counts["jobs"][0]["summary"]["erroredTrials"] = 1
        mutations.append(("counts", counts, "must sum to completed trials"))

        coverage = report()
        coverage["jobs"][0]["summary"]["reward"] = metric(3, 1.5)
        mutations.append(("coverage", coverage, "count exceeds completedTrials"))

        malformed_alias = report()
        malformed_alias["jobs"][0]["trials"][0]["tokens"]["cache"] = []
        mutations.append(
            ("malformed-alias", malformed_alias, "tokens.cache must be a finite number")
        )

        mixed_time = report()
        mixed_time["jobs"][0]["startedAt"] += "+00:00"
        mutations.append(("mixed-time", mixed_time, "must either both include a timezone"))

        invalid_generated = report()
        invalid_generated["generatedAt"] = "not-a-timestamp"
        mutations.append(("generated", invalid_generated, "must be an ISO 8601 timestamp"))

        nonfinite = report()
        nonfinite["jobs"][0]["summary"]["costUsd"] = {
            "count": 2,
            "total": float("nan"),
            "average": float("nan"),
        }
        mutations.append(("nonfinite", nonfinite, "must be a finite number"))

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for case, value, expected_error in mutations:
                with self.subTest(case=case):
                    report_path = root / case / "final-report.json"
                    write_json(
                        report_path,
                        value,
                        allow_nan=case == "nonfinite",
                    )
                    result = self.run_cli([report_path], root / f"output-{case}")
                    self.assertEqual(result.returncode, 2, result.stdout)
                    self.assertIn(expected_error, result.stderr)
                    self.assertNotIn("SEALED-", result.stderr)
                    self.assertFalse((root / f"output-{case}").exists())

    def test_compact_and_native_rows_remain_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            compact = report("compact")
            del compact["jobs"][0]["trials"]
            native = report("native")
            native["passThreshold"] = 1
            trials = native["jobs"][0]["trials"]
            trials[0].update(id="SEALED-a", reward=1, passed=True, error=None)
            trials[1].update(id="SEALED-b", reward=0, passed=False, error=None)
            write_json(root / "compact.json", compact)
            write_json(root / "native.json", native)
            result = self.run_cli([root / "compact.json", root / "native.json"], root / "comparison")
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in OUTPUT_FILES:
                self.assertNotIn(b"SEALED-", (root / "comparison" / name).read_bytes())

    def test_partial_aggregate_totals_are_labeled_with_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            value = report()
            summary = value["jobs"][0]["summary"]
            summary["reward"] = metric(1, 1.0)
            summary["totalTokens"] = metric(1, 120.0)
            summary["agentLatencyMs"] = metric(1, 1000.0)
            summary["costUsd"] = metric(1, 0.1)
            report_path = root / "report" / "final-report.json"
            write_json(report_path, value)
            output = root / "comparison"
            result = self.run_cli([report_path], output)
            self.assertEqual(result.returncode, 0, result.stderr)

            markdown = (output / "comparison-report.md").read_text("utf-8")
            for expected in (
                "1.000 (1/2)",
                "120 (1/2)",
                "0.1000 (1/2)",
                "1.0 s (1/2)",
            ):
                self.assertIn(expected, markdown)
            svg_text = (output / "resource-comparison.svg").read_text("utf-8")
            self.assertIn("120.00 (1/2)", svg_text)
            self.assertIn("$0.1000 (1/2)", svg_text)
            self.assertIn("1.00s (1/2)", svg_text)

            namespace = "{http://www.w3.org/2000/svg}"
            resource_svg = ET.parse(output / "resource-comparison.svg").getroot()
            token_row_rects = [
                element
                for element in resource_svg.findall(f".//{namespace}rect")
                if element.get("height") == "26"
            ]
            token_row_fills = {element.get("fill") for element in token_row_rects}
            self.assertIn("#e7e7e7", token_row_fills)
            self.assertIn("#828282", token_row_fills)
            for component_color in ("#9e1b32", "#333e48", "#9c9c9c"):
                self.assertNotIn(component_color, token_row_fills)
            gray_bars = [
                element
                for element in token_row_rects
                if element.get("fill") == "#828282"
            ]
            self.assertEqual(len(gray_bars), 1)
            gray_x = float(gray_bars[0].get("x", "nan"))
            gray_width = float(gray_bars[0].get("width", "nan"))
            self.assertEqual(gray_x, 318.0)
            self.assertGreater(gray_width, 0.0)
            self.assertLessEqual(gray_width, 610.0)
            self.assertLessEqual(gray_x + gray_width, 928.0)

    def test_partial_timing_cannot_produce_an_efficiency_point(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = report()
            data["jobs"][0]["summary"]["agentLatencyMs"] = metric(1, 1_000.0)
            path = root / "final-report.json"
            write_json(path, data)
            output = root / "comparison"
            result = self.run_cli([path], output)
            self.assertEqual(result.returncode, 0, result.stderr)
            chart = (output / "efficiency-frontier.svg").read_text(encoding="utf-8")
            self.assertIn("No completed run has full cost", chart)
            self.assertEqual(len(ET.fromstring(chart).findall(".//{*}circle")), 1)  # Legend only.

    def test_existing_outputs_require_explicit_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            report_path = root / "final-report.json"
            write_json(report_path, report())
            output = root / "comparison"
            first = self.run_cli([report_path], output)
            self.assertEqual(first.returncode, 0, first.stderr)
            before = {name: (output / name).read_bytes() for name in OUTPUT_FILES}

            refused = self.run_cli([report_path], output)
            self.assertEqual(refused.returncode, 2)
            self.assertIn("refusing to overwrite", refused.stderr)
            self.assertEqual(
                before, {name: (output / name).read_bytes() for name in OUTPUT_FILES}
            )

            replaced = self.run_cli([report_path], output, "--overwrite")
            self.assertEqual(replaced.returncode, 0, replaced.stderr)
            self.assertEqual(
                before, {name: (output / name).read_bytes() for name in OUTPUT_FILES}
            )


if __name__ == "__main__":
    unittest.main()
