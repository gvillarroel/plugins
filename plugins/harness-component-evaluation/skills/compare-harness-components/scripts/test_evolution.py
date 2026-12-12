"""Offline transition, isolation and replay checks for linked development rounds."""

import copy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree

from pypdf import PdfReader

import compare_components as cmp
import evolution
from evolution_report import EvolutionBrief


class EvolutionTests(unittest.TestCase):
    def setUp(self):
        self.first = cmp.make_schedule(cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes()))
        self.rows = list(cmp.demo_rows(self.first))
        self.change = cmp.read_json((cmp.EXAMPLES / "change.json").read_bytes())
        self.second = cmp.next_round(self.first, self.rows, self.change)
        self.rerun = list(cmp.demo_rows(self.second))

    def compare(self):
        return evolution.compare_rounds(self.first, self.rows, self.change, self.second, self.rerun)

    def test_unchanged_cases_and_paired_baseline_drift(self):
        result = self.compare()
        candidate = result["transitions"]["candidate"]
        self.assertEqual(candidate["counts"], {"retained": 11, "lost": 0, "gained": 0, "neither": 1})
        self.assertEqual(candidate["changed_measurements"], [])
        for row in self.rerun:
            if row["arm"] == "baseline" and row["case"] == "t12":
                row["passed"] = True
        result = self.compare()
        self.assertEqual(result["transitions"]["baseline"]["cases"]["gained"], ["t12"])
        self.assertEqual(result["transitions"]["candidate"], candidate)
        self.assertEqual(result["paired"]["before"]["neither"], ["t12"])
        self.assertEqual(result["paired"]["after"]["baseline_only"], ["t12"])
        brief = EvolutionBrief(result["aggregate"])
        self.assertIn("5 of 12 tasks in round 1 (R1) and 6 of 12 in round 2 (R2)", brief.details[0])
        self.assertEqual(result["lineage"]["after"]["evidence_digest"],
                         cmp.compare(self.second, self.rerun)["evidence_digest"])
        self.rows.reverse()
        self.rerun.reverse()
        self.assertEqual(result, self.compare())

    def test_preservation_can_change_without_a_primary_loss(self):
        row = next(r for r in self.rerun if r["arm"] == "candidate" and r["case"] == self.change["preserve"])
        row["critical"] = True
        row["checks"]["tool"] = False
        result = self.compare()
        focus = result["focus"]["preserve"]
        self.assertEqual(focus["before"]["critical"], 0)
        self.assertEqual(focus["after"]["critical"], 1)
        self.assertEqual(focus["after"]["check_misses"]["tool"], 1)
        self.assertEqual(result["transitions"]["candidate"]["cases"]["lost"], [])
        self.assertIn(focus, result["transitions"]["candidate"]["changed_measurements"])
        self.assertEqual([d["critical"] for d in result["aggregate"]["diagnostics"]], [0, 1, 0, 0])

    def test_partial_changes_with_custom_component_and_no_checks(self):
        plan = dict(self.first["plan"], kind="router", repeats=4, checks=[],
                    baseline={"label": "Static", "value": "fixed"},
                    candidate={"label": "Router A", "value": "router-a"})
        first = cmp.make_schedule(plan)
        change = dict(self.change, candidate={"label": "Router B", "value": "router-b"})

        def observations(schedule, passes):
            return [dict(run, passed=run["case"] != change["failure"] or run["repeat"] <= passes,
                         checks={}, critical=False, cost_usd=None, tokens=None, latency_s=None)
                    for run in schedule["runs"]]

        rows = observations(first, 1)
        second = cmp.next_round(first, rows, change)
        result = evolution.compare_rounds(first, rows, change, second, observations(second, 3))
        transition = result["transitions"]["candidate"]
        self.assertEqual(transition["rate_change_pp"], 0)
        self.assertEqual(transition["cases"]["neither"], [change["failure"]])
        self.assertEqual(transition["changed_measurements"], [result["focus"]["failure"]])
        self.assertEqual(result["focus"]["failure"]["after"]["passes"], 3)
        self.assertEqual(result["focus"]["failure"]["after"]["check_misses"], {})

    def test_same_totals_different_trace_locations_stay_private(self):
        failure = self.change["failure"]
        for row in self.rerun:
            if row["arm"] == "candidate" and row["case"] == failure:
                row["checks"]["tool"] = row["repeat"] == 2
        data = evolution.compare_rounds(self.first, iter(self.rows), self.change, self.second, iter(self.rerun))
        focus = data["focus"]["failure"]
        before, after = focus["before"], focus["after"]
        self.assertEqual(before["check_misses"], after["check_misses"])
        counts = data["check_outcomes"]
        self.assertEqual(counts["before"]["candidate"]["tool"], {
            "task_pass_check_pass": 34, "task_pass_check_miss": 0,
            "task_fail_check_pass": 0, "task_fail_check_miss": 2})
        self.assertEqual(counts["after"]["candidate"]["tool"], {
            "task_pass_check_pass": 33, "task_pass_check_miss": 1,
            "task_fail_check_pass": 1, "task_fail_check_miss": 1})
        self.assertEqual(counts["before"]["baseline"], counts["after"]["baseline"])
        self.assertNotIn("check_outcomes", data["aggregate"])
        self.assertEqual(before["failed_attempts"], [2, 3])
        self.assertEqual(before["failed_checks"]["tool"], [2, 3])
        self.assertEqual(after["failed_checks"]["tool"], [1, 3])
        self.assertEqual(data["transitions"]["candidate"]["changed_measurements"], [focus])
        self.assertNotIn("failed_checks", cmp.canonical(data["aggregate"]))
        self.assertNotIn(failure, cmp.canonical(data["aggregate"]))
        self.assertEqual(data, self.compare())

    def test_reject_mismatched_lineage_and_rebuilt_controls(self):
        for field, new in (("study", "other-id"), ("seed", 7),
                           ("controls", dict(self.first["plan"]["controls"], model="other"))):
            altered = cmp.make_schedule(dict(self.second["plan"], **{field: new}))
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Second schedule"):
                evolution.compare_rounds(self.first, self.rows, self.change, altered, list(cmp.demo_rows(altered)))
        with self.assertRaisesRegex(ValueError, "Second schedule"):
            evolution.compare_rounds(self.first, self.rows, dict(self.change, hypothesis="Changed."),
                                     self.second, self.rerun)
        self.rows[0]["tokens"] += 1
        with self.assertRaisesRegex(ValueError, "Second schedule"):
            self.compare()

    def test_missing_duplicate_stale_or_critical_evidence(self):
        for rows in (self.rerun[:-1], self.rerun + self.rerun[:1], self.rows):
            with self.assertRaises(ValueError):
                evolution.compare_rounds(self.first, self.rows, self.change, self.second, rows)
        for row in self.rows:
            if row["arm"] == "candidate" and row["case"] == self.change["preserve"]:
                row["critical"] = True
        with self.assertRaises(ValueError):
            self.compare()

    def test_private_rounds_rejected_before_reading_results(self):
        with tempfile.TemporaryDirectory() as temp:
            for field in ("first", "second"):
                for split in ("validation", "holdout"):
                    first, second = copy.deepcopy(self.first), copy.deepcopy(self.second)
                    (first if field == "first" else second)["plan"]["split"] = split
                    with self.subTest(field=field, split=split), self.assertRaisesRegex(ValueError, "development"):
                        evolution.compare_rounds(first, [], {}, second, [])
            folder = Path(temp)
            cmp.write_new(folder / "a.json", first)
            cmp.write_new(folder / "b.json", second)
            result = self.run_cli(folder, "compare", "a.json", "missing.jsonl", "missing.json",
                                  "b.json", "missing.jsonl", "--out", "private.json")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("development schedules only", result.stderr)
            self.assertFalse((folder / "private.json").exists())

    @staticmethod
    def run_cli(folder, *args):
        return subprocess.run([sys.executable, "-X", "utf8", evolution.__file__, *args], cwd=folder,
                              capture_output=True, encoding="utf-8")

    def test_blank_lines_replay_and_lineage_precedes_second_evidence_read(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            evolution._demo(folder)
            for name in ("first", "second"):
                path = folder / name / "results.jsonl"
                path.write_bytes(b"\xef\xbb\xbf\r\n" + path.read_bytes() + b" \t\n")
            args = ("compare", "first/schedule.json", "first/results.jsonl", "change.json", "second/schedule.json")
            result = self.run_cli(folder, *args, "second/results.jsonl", "--out", "again.json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((folder / "again.json").read_bytes(), (folder / "evolution.json").read_bytes())
            path = folder / "change.json"
            path.write_text(cmp.canonical(dict(self.change, hypothesis="Changed.")), encoding="utf-8")
            rejected = self.run_cli(folder, *args, "unavailable.jsonl", "--out", "wrong.json")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Second schedule does not match", rejected.stderr)
            self.assertNotIn("unavailable.jsonl", rejected.stderr)
            self.assertFalse((folder / "wrong.json").exists())

    def test_demo_replays_with_offsetting_changes_without_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            demo = self.run_cli(folder, "demo", "--out", "example")
            self.assertEqual(demo.returncode, 0, demo.stderr)
            example = folder / "example"
            args = ("compare", "first/schedule.json", "first/results.jsonl", "change.json",
                    "second/schedule.json", "second/results.jsonl", "--out", "replay.json")
            replay = self.run_cli(example, *args)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertNotEqual(self.run_cli(example, *args).returncode, 0)
            raw = (example / "evolution.json").read_bytes()
            self.assertEqual(raw, (example / "replay.json").read_bytes())
            data = cmp.read_json(raw)
            self.assertTrue(data["synthetic"])
            candidate = data["transitions"]["candidate"]
            self.assertEqual(candidate["rate_change_pp"], 0)
            self.assertEqual(candidate["cases"]["gained"], ["t12"])
            self.assertEqual(candidate["cases"]["lost"], ["t02"])
            self.assertEqual(data["focus"]["failure"]["before"]["passes"], 1)
            self.assertEqual(data["focus"]["failure"]["after"]["passes"], 3)
            self.assertEqual(data["focus"]["preserve"]["after"], data["focus"]["preserve"]["before"])
            self.assertEqual(data["paired"]["after"]["baseline_only"], ["t02"])
            for key in (b'"decision"', b'"recommendation"', b'"next_step"', b'"hypothesis"', b'"controls"'):
                self.assertNotIn(key, raw)
            self.assertFalse((example / "replay").exists())

    def test_shared_brief_displays_offsetting_changes_and_no_private_material(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            evolution._demo(folder)
            report = folder / "report"
            self.assertEqual({f.name for f in report.iterdir()}, {"report.md", "report.pdf", "reliability.svg"})
            md = (report / "report.md").read_text(encoding="utf-8")
            pages = PdfReader(report / "report.pdf", strict=True).pages
            self.assertEqual(len(pages), 1)
            pdf = " ".join(pages[0].extract_text().split())
            chart = ElementTree.parse(report / "reliability.svg").getroot()
            self.assertIn("](reliability.svg)", md)
            self.assertIn("#9e1b32", md)
            for text in (md, pdf):
                self.assertEqual(text.count("Synthetic example"), 1)
                self.assertEqual(text.count("11 of 12"), 2)
                self.assertIn("0.0 percentage points", text)
                self.assertIn("95% confidence interval", text)
                self.assertIn("±1 SD", text)
                self.assertIn("They do not isolate the effect", text)
                plain = " ".join(text.replace("|", " ").split())
                for fact in ("Candidate 12 10 1 1 0", "Fixed baseline 12 5 0 0 7",
                             "Direct queries 4 3 1 0 0", "Missing filters 4 3 0 1 0",
                             "Tasks never passed 0 0 6 6", "Failed attempts 2 1 20 20"):
                    self.assertIn(fact, plain)
            for text in (md, pdf, ElementTree.tostring(chart, encoding="unicode")):
                for private in ("t12", "t01", "t02", self.change["study"], self.change["hypothesis"],
                                "query-plugin@", "Decision", "Next step", "Recommendation"):
                    self.assertNotIn(private, text)

    def test_many_groups_follow_aggregate_failures(self):
        data = self.compare()["aggregate"]
        data["groups"] = {f"Group {i}": dict(retained=2, lost=0, gained=0, neither=0)
                          for i in range(6)}
        self.assertEqual([title for title, _, _ in EvolutionBrief(data).tables],
                         ["Task transitions", "Task consistency and failures", "Candidate transitions by task group"])

    def test_shared_families_singletons_and_identical_labels(self):
        plan = copy.deepcopy(self.first["plan"])
        plan["cases"][0]["family"] = plan["cases"][1]["family"]
        plan["cases"][0]["category"] = "Unique example"
        first = cmp.make_schedule(plan)
        rows = list(cmp.demo_rows(first))
        change = copy.deepcopy(self.change)
        change["candidate"]["label"] = plan["candidate"]["label"]
        second = cmp.next_round(first, rows, change)
        data = evolution.compare_rounds(first, rows, change, second, list(cmp.demo_rows(second)))
        self.assertEqual(data["aggregate"]["groups"], {})
        self.assertIsNone(data["aggregate"]["uncertainty"]["delta_ci_pp"])
        brief = EvolutionBrief(data["aggregate"])
        self.assertEqual([arm[0] for arm in brief.arms], ["Round 1", "Round 2"])
        self.assertIn("share a family", brief.caption)

    def test_report_dir_is_opt_in_fresh_and_separate_from_private_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "demo"
            evolution._demo(folder)
            args = ("compare", "first/schedule.json", "first/results.jsonl", "change.json",
                    "second/schedule.json", "second/results.jsonl", "--report-dir", "share", "--out")
            self.assertNotEqual(self.run_cli(folder, *args, "share/private.json").returncode, 0)
            self.assertFalse((folder / "share").exists())
            rendered = self.run_cli(folder, *args, "private.json")
            self.assertEqual(rendered.returncode, 0, rendered.stderr)
            self.assertNotEqual(self.run_cli(folder, *args, "other.json").returncode, 0)
            self.assertFalse((folder / "other.json").exists())
            for path in (folder / "report").iterdir():
                self.assertEqual(path.read_bytes(), (folder / "share" / path.name).read_bytes())


if __name__ == "__main__":
    unittest.main()
