"""Offline tests for paired measurements, accounting, provenance and iteration."""

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compare_components as cmp


class PairedTests(unittest.TestCase):
    def setUp(self):
        self.plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        self.schedule = cmp.make_schedule(self.plan)
        self.rows = list(cmp.demo_rows(self.schedule))
        self.change = {"study": "round-two", "hypothesis": "Reduce retrieval misses.",
                       "candidate": {"label": "New plugin", "value": "plugin@demo-2"},
                       "failure": "t12", "preserve": "t01"}

    def test_balanced_order_and_one_factor_controls(self):
        runs = self.schedule["runs"]
        self.assertEqual(72, len(runs))
        self.assertEqual(18, sum(r["arm"] == "candidate" for r in runs[::2]))
        for a, b in zip(runs[::2], runs[1::2]):
            self.assertNotEqual(a["arm"], b["arm"])
            self.assertNotEqual(a["config_digest"], b["config_digest"])
            self.assertEqual((a["case"], a["repeat"]), (b["case"], b["repeat"]))
        self.assertEqual(self.schedule, cmp.make_schedule(self.plan))
        self.plan["controls"]["plugin"] = "enabled"
        with self.assertRaises(ValueError):
            cmp.make_schedule(self.plan)

    def test_arbitrary_component_and_model(self):
        for kind in ("memory", "router", "stopping-policy", "model", "tools", "grader"):
            plan = dict(self.plan, kind=kind, controls=dict(self.plan["controls"]))
            plan["controls"].pop(kind, None)
            s = cmp.make_schedule(plan)
            self.assertEqual(kind, cmp.compare(s, list(cmp.demo_rows(s)))["kind"])

    def test_exact_test_does_not_count_repeats_as_independent(self):
        self.assertEqual(0.125, cmp.mcnemar(4, 0))
        self.assertEqual(1, cmp.mcnemar(0, 0))
        self.assertEqual(0.375, cmp.mcnemar(1, 4))
        s = cmp.compare(self.schedule, self.rows[::-1])
        self.assertEqual((6, 0, 6), (s["wins"], s["losses"], s["ties"]))
        self.assertEqual(0.03125, s["p_value"])
        self.assertAlmostEqual(11 / 12, s["candidate"]["reliable"])
        self.assertEqual(1, s["candidate"]["any_pass"])
        self.assertAlmostEqual(34 / 36, s["candidate"]["success"])
        self.assertEqual(50, s["delta_pp"])
        self.assertTrue(s["synthetic"])
        self.assertTrue(s["meets_gates"])
        self.assertEqual([], s["gate_findings"])
        self.assertFalse({"decision", "takeaway", "next_step", "reasons"} & s.keys())
        self.assertNotIn(self.plan["cases"][0]["checksum"], json.dumps(s))
        self.assertEqual(s, cmp.compare(self.schedule, self.rows))

    def test_task_bootstrap_and_paired_interval(self):
        for kind, expected_sd, bounds, overlap in (
                ("plugin", (14.23, 7.98), (13.625899, 74.621840), []),
                ("harness", (14.23, 13.61), (-24.410196, 39.745681), [53.1, 72.6])):
            plan = cmp.read_json((cmp.EXAMPLES / f"{kind}.json").read_bytes())
            for k in (2, 3, 6):
                schedule = cmp.make_schedule(dict(plan, repeats=k))
                data = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
                u = data["uncertainty"]
                self.assertEqual(u["confidence_level"], 0.95)
                for arm, sd in zip(cmp.ARMS, expected_sd):
                    self.assertAlmostEqual(data[arm]["rate_bootstrap_sd"] * 100, sd, places=2)
                for limit, expected in zip(u["delta_ci_pp"], bounds):
                    self.assertAlmostEqual(limit, expected, places=5)
                self.assertEqual([round(x, 1) for x in u["sd_overlap_pct"]], overlap)

    def test_score_boundaries_confidence_and_symmetry(self):
        for wins, losses in [(0, 0), (12, 0), (0, 12), (2, 1), (4, 0), (5, 7)]:
            lo, hi = cmp.paired_score_interval(wins, losses, 12, 0.05)
            other = cmp.paired_score_interval(losses, wins, 12, 0.05)
            self.assertAlmostEqual(lo, -other[1])
            self.assertAlmostEqual(hi, -other[0])
            self.assertTrue(-100 <= lo <= 100 * (wins - losses) / 12 <= hi <= 100)
            wider = cmp.paired_score_interval(wins, losses, 12, 0.01)
            self.assertTrue(wider[0] <= lo < hi <= wider[1])
        self.assertAlmostEqual(cmp.paired_score_interval(0, 0, 12, 0.05)[1], 24.2494007)

    def test_one_pair_is_descriptive(self):
        schedule = cmp.make_schedule(dict(self.plan, cases=self.plan["cases"][:1]))
        data = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
        self.assertIsNone(data["uncertainty"]["delta_ci_pp"])
        self.assertIsNone(data["uncertainty"]["sd_overlap_pct"])
        self.assertIsNone(data["baseline"]["rate_bootstrap_sd"])

    def test_no_inference_for_correlated_cases(self):
        self.plan["cases"][0]["family"] = self.plan["cases"][1]["family"]
        schedule = cmp.make_schedule(self.plan)
        s = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
        self.assertEqual(11, s["families"])
        self.assertIsNone(s["p_value"])
        self.assertIsNone(s["uncertainty"]["delta_ci_pp"])
        self.assertIsNone(s["uncertainty"]["sd_overlap_pct"])
        self.assertIsNone(s["candidate"]["rate_bootstrap_sd"])
        self.assertFalse(s["meets_gates"])
        self.assertTrue(any(f["observed"] is None for f in s["gate_findings"]))

    def test_schedule_drift_and_wrong_observations(self):
        for field, value in (("passed", 1), ("critical", "false"), ("checks", {"tool": True}),
                             ("repeat", True), ("config_digest", "other"), ("checksum", "wrong"),
                             ("latency_s", -1), ("latency_s", "0.1"), ("tokens", 1.5),
                             ("cost_usd", float("nan")), ("cost_usd", float("inf")), ("error", "timeout")):
            rows = self.rows.copy()
            rows[0] = dict(rows[0], **{field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                cmp.compare(self.schedule, rows)
        for rows in [self.rows[:-1], self.rows + self.rows[:1], self.rows[1:] + self.rows[-1:]]:
            with self.assertRaises(ValueError):
                cmp.compare(self.schedule, rows)
        self.schedule["plan"]["controls"]["model"] = "changed"
        with self.assertRaises(ValueError):
            cmp.compare(self.schedule, self.rows)

    def test_schedule_size_drift_precedes_expansion_and_evidence(self):
        from unittest.mock import patch

        self.plan["repeats"] = 1000000000
        with patch.object(cmp, "make_schedule", side_effect=AssertionError("Unexpected expansion")):
            with self.assertRaisesRegex(ValueError, "Run count"):
                cmp.compare(self.schedule, cmp.read_rows(Path("missing.jsonl")))

    def test_reject_invalid_design(self):
        for update in [{"repeats": 0}, {"repeats": True}, {"gates": dict(self.plan["gates"], alpha=2)},
                       {"candidate": dict(self.plan["candidate"], model="second-change")},
                       {"checks": self.plan["checks"] * 2}, {"cases": self.plan["cases"] * 2}]:
            with self.assertRaises(ValueError):
                cmp.make_schedule(dict(self.plan, **update))
        with self.assertRaises(ValueError):
            cmp.read_json('{"x":0,"x":1}')

    def test_nulls_are_not_zero_or_ignored(self):
        row = next(r for r in self.rows if r["arm"] == "candidate")
        row.update(cost_usd=None, tokens=None, latency_s=None)
        s = cmp.compare(self.schedule, self.rows)
        for field in cmp.LIMITS:
            self.assertIsNone(s["candidate"][field])
        self.assertFalse(s["meets_gates"])
        self.assertTrue(any(f["observed"] is None for f in s["gate_findings"]))

    def test_candidate_must_clear_every_guardrail(self):
        for change in ({"critical": True}, {"cost_usd": 100}, {"latency_s": 100},
                       {"checks": {"tool": False, "evidence": True}}):
            rows = [dict(r, **change) if r["arm"] == "candidate" else r for r in self.rows]
            self.assertFalse(cmp.compare(self.schedule, rows)["meets_gates"])
        # One regression vetoes even a statistically significant net improvement.
        plan = copy.deepcopy(self.plan)
        plan["gates"]["max_losses"] = 1
        s = cmp.make_schedule(plan)
        rows = [dict(r, passed=(r["arm"] == "candidate") != (r["case"] == "t01")) for r in cmp.demo_rows(s)]
        result = cmp.compare(s, rows)
        self.assertLess(result["p_value"], 0.05)
        self.assertEqual(result["regression_failures"], 1)
        self.assertFalse(result["meets_gates"])

    def test_next_round_retains_baseline_controls_and_cases(self):
        schedule = cmp.next_round(self.schedule, self.rows, self.change)
        cmp.verify_schedule(schedule)
        for key in ("baseline", "controls", "cases", "gates", "seed", "synthetic", "split"):
            self.assertEqual(self.plan[key], schedule["plan"][key])
        self.assertNotEqual(schedule["digest"], self.schedule["digest"])
        self.assertIn("parent", schedule["plan"])
        for change in [{"failure": "t02"}, {"preserve": "t12"}, {"candidate": self.plan["candidate"]},
                       {"controls": {}}]:
            with self.assertRaises(ValueError):
                cmp.next_round(self.schedule, self.rows, {**self.change, **change})

    def test_private_evidence_cannot_drive_iteration(self):
        for split in ("validation", "holdout"):
            schedule = cmp.make_schedule(dict(self.plan, split=split))
            rows = list(cmp.demo_rows(schedule))
            self.assertTrue(cmp.compare(schedule, rows)["meets_gates"])
            with self.assertRaises(ValueError):
                cmp.next_round(schedule, rows, self.change)

    def test_cli_rejects_ineligible_inputs_before_opening_private_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def rejected(command, plan, reason, critical=False):
                schedule = cmp.make_schedule(plan)
                cmp.write_new(root / "schedule.json", schedule)
                if plan["split"] == "development":
                    rows = list(cmp.demo_rows(schedule))
                    next(r for r in rows if r["arm"] == "candidate")["critical"] = critical
                    (root / "results").write_text("\n".join(map(cmp.canonical, rows)), encoding="utf-8")
                result = subprocess.run([sys.executable, "-X", "utf8", cmp.__file__, command,
                                         "schedule.json", "results", "sealed.json", "--out", "out"],
                                        cwd=root, capture_output=True, encoding="utf-8")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
                self.assertNotIn("sealed.json", result.stderr)
                self.assertFalse((root / "out").exists())
                (root / "schedule.json").unlink()

            for split in ("validation", "holdout"):
                for command in ("iterate", "validate"):
                    rejected(command, dict(self.plan, split=split), "development schedule")
            rejected("validate", self.plan, "No private cohort digest")
            self.plan["controls"]["validation_lock"] = "a" * 64
            rejected("validate", self.plan, "qualifying development", critical=True)

    def test_validation_seal_freezes_candidate_and_blocks_leakage(self):
        fresh = {"id": "v1", "family": "independent", "checksum": "b" * 64, "suite": "capability"}
        for shared in (None, "family", "checksum", "id"):
            case = dict(fresh)
            if shared:
                case[shared] = self.plan["cases"][0][shared]
            private = json.dumps({"study": "confirm", "cases": [case]}).encode()
            self.plan["controls"]["validation_lock"] = hashlib.sha256(private).hexdigest()
            schedule = cmp.make_schedule(self.plan)
            rows = list(cmp.demo_rows(schedule))
            if shared:
                with self.assertRaises(ValueError):
                    cmp.validation_schedule(schedule, rows, private)
                continue
            validated = cmp.validation_schedule(schedule, rows, private)
            self.assertEqual(validated["plan"]["split"], "validation")
            for key in ("baseline", "candidate", "controls", "gates", "repeats"):
                self.assertEqual(self.plan[key], validated["plan"][key])
            with self.assertRaises(ValueError):
                cmp.validation_schedule(schedule, rows, private + b" ")
            next(r for r in rows if r["arm"] == "candidate")["critical"] = True
            with self.assertRaises(ValueError):
                cmp.validation_schedule(schedule, rows, private)

    def test_categories_are_optional_and_frozen(self):
        plan = copy.deepcopy(self.plan)
        plan["cases"][0]["category"] = " "
        with self.assertRaises(ValueError):
            cmp.make_schedule(plan)
        del plan["cases"][0]["category"]
        with self.assertRaises(ValueError):
            cmp.make_schedule(plan)
        for case in plan["cases"]:
            case.pop("category", None)
        s = cmp.make_schedule(plan)
        self.assertEqual(cmp.compare(s, list(cmp.demo_rows(s)))["breakdown"]["categories"], [])
        self.schedule["plan"]["cases"][0]["category"] = "changed"
        with self.assertRaises(ValueError):
            cmp.compare(self.schedule, self.rows)

    def test_private_splits_never_emit_a_case_file_or_subgroups(self):
        for split in ("validation", "holdout"):
            plan = dict(self.plan, split=split)
            schedule = cmp.make_schedule(plan)
            with tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)
                cmp.report(schedule, list(cmp.demo_rows(schedule)), folder)
                self.assertFalse((folder / "development-cases.json").exists())
                summary = cmp.read_json((folder / "summary.json").read_bytes())
                for key in ("suites", "categories"):
                    self.assertEqual(summary["breakdown"][key], [])
                for name in ("report.md", "summary.json", "reliability.svg"):
                    content = (folder / name).read_text(encoding="utf-8")
                    self.assertNotIn(plan["cases"][0]["category"], content)
                    self.assertNotIn(plan["cases"][0]["checksum"], content)

    def test_published_examples_match_frozen_teaching_cases(self):
        from pypdf import PdfReader
        from component_report import write_reports

        samples = Path(__file__).resolve().parents[3] / "docs" / "examples"
        if not samples.exists():
            self.skipTest("Standalone skill without plugin documentation")
        for kind, filename in (("plugin", "plugin-off-vs-on"), ("harness", "codex-vs-pi")):
            plan = cmp.read_json((cmp.EXAMPLES / f"{kind}.json").read_bytes())
            schedule = cmp.make_schedule(plan)
            summary = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
            with tempfile.TemporaryDirectory() as temp:
                write_reports(summary, Path(temp))
                md = (Path(temp) / "report.md").read_text(encoding="utf-8")
                self.assertEqual(md.replace("](reliability.svg)", f"]({filename}.svg)"),
                                 (samples / f"{filename}.md").read_text(encoding="utf-8"))
                self.assertEqual((Path(temp) / "reliability.svg").read_text(encoding="utf-8"),
                                 (samples / f"{filename}.svg").read_text(encoding="utf-8"))
                for pdf in (samples / f"{filename}.pdf", Path(temp) / "report.pdf"):
                    pages = PdfReader(pdf, strict=True).pages
                    self.assertEqual(len(pages), 1)
                    content = " ".join(pages[0].extract_text().split())
                    for fact in ("Synthetic example", "Task outcomes", "Evaluation details",
                                 "95% confidence interval", "±14.2 pp",
                                 "+13.6 to +74.6 pp" if kind == "plugin" else "-24.4 to +39.7 pp",
                                 summary["baseline"]["label"], summary["candidate"]["label"],
                                 "0.01665", "0.01865", "+50.0 percentage points" if kind == "plugin"
                                 else "+8.3 percentage points"):
                        self.assertIn(fact, content)

    def test_cli_separate_brief_contains_only_reviewable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cmp.write_new(root / "schedule.json", self.schedule)
            (root / "rows").write_text("\n".join(map(cmp.canonical, self.rows)), encoding="utf-8-sig")

            def render(private, public):
                return subprocess.run([sys.executable, "-X", "utf8", cmp.__file__, "report",
                                       "schedule.json", "rows", "--out", private, "--report-dir", public],
                                      cwd=root, capture_output=True, encoding="utf-8")

            for private, public in (("x", "x"), ("x/sub", "x"), ("x", "x/sub")):
                self.assertNotEqual(render(private, public).returncode, 0)
                self.assertFalse((root / "x").exists())
            result = render("private", "brief")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual({p.name for p in (root / "brief").iterdir()},
                             {"report.pdf", "report.md", "reliability.svg"})
            self.assertEqual({p.name for p in (root / "private").iterdir()},
                             {"summary.json", "development-cases.json"})
            data = cmp.read_json((root / "private/development-cases.json").read_bytes())
            self.assertEqual(data["check_outcomes"]["candidate"]["tool"]["task_fail_check_miss"], 2)
            for path in (root / "brief").iterdir():
                for field in (self.schedule["digest"], self.plan["hypothesis"], "check_outcomes"):
                    self.assertNotIn(field.encode(), path.read_bytes())
            self.assertNotEqual(render("another", "brief").returncode, 0)
            self.assertFalse((root / "another").exists())

    def test_dangling_file_link_does_not_redirect_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            try:
                (root / "report.pdf").symlink_to(root / "outside")
            except OSError:
                self.skipTest("Creating symlinks is unavailable")
            with self.assertRaisesRegex(ValueError, "fresh report"):
                cmp.report(self.schedule, self.rows, root)
            self.assertFalse((root / "outside").exists())
            self.assertFalse((root / "report.md").exists())

    def test_cli_roundtrip_and_refusal_to_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def run(*args):
                return subprocess.run([sys.executable, "-X", "utf8", cmp.__file__, *args],
                                      capture_output=True, cwd=temp, encoding="utf-8")
            first = run("demo", "plugin", "--out", "sample")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("Synthetic example. Paired tasks: 12.", first.stdout)
            self.assertNotEqual(run("demo", "plugin", "--out", "sample").returncode, 0)
            self.assertEqual(run("plan", cmp.EXAMPLES / "plugin.json", "--out", "schedule.json").returncode, 0)
            result = run("report", "schedule.json", "sample/results.jsonl", "--out", "new")
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("report.md", "report.pdf", "summary.json", "reliability.svg", "development-cases.json"):
                self.assertEqual((root / "sample" / name).read_bytes(), (root / "new" / name).read_bytes())
            (root / "existing").mkdir()
            chart = root / "existing" / "reliability.svg"
            chart.write_text("keep", encoding="utf-8")
            self.assertNotEqual(run("report", "schedule.json", "sample/results.jsonl",
                                    "--out", "existing").returncode, 0)
            self.assertEqual(chart.read_text(encoding="utf-8"), "keep")
            cmp.write_new(root / "change.json", self.change)
            again = run("iterate", "schedule.json", "sample/results.jsonl", "change.json", "--out", "next.json")
            self.assertEqual(again.returncode, 0, again.stderr)
            cmp.verify_schedule(cmp.read_json((root / "next.json").read_bytes()))


if __name__ == "__main__":
    unittest.main()
