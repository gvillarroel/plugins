"""Exercise the private preflight independently of score generation."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import compare_components as cmp
import coverage_audit as coverage


def fixture(split="development"):
    plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
    schedule = cmp.make_schedule(dict(plan, split=split, cases=plan["cases"][:3], repeats=2))
    return schedule, list(cmp.demo_rows(schedule))


class CoverageTests(unittest.TestCase):
    def test_complete_ignores_scores_and_separates_optional_missing_data(self):
        schedule, rows = fixture()
        rows[0].update(cost_usd=None, tokens=None)
        results = coverage.audit(schedule, map(json.dumps, rows))
        self.assertTrue(results["complete"])
        self.assertEqual(results["pairs"]["both"], 6)
        self.assertEqual(results["unmeasured"][rows[0]["arm"]]["tokens"], 1)
        self.assertEqual(results["details"][0]["unmeasured"], ["cost_usd", "tokens"])
        flipped = [dict(r, passed=not r["passed"], critical=not r["critical"]) for r in rows]
        self.assertEqual(coverage.audit(schedule, map(json.dumps, flipped)), results)
        self.assertFalse({"passed", "failed", "decision", "p_value"} & results.keys())

    def test_missing_partial_and_duplicate_slot_counts(self):
        schedule, rows = fixture()
        # One pair absent, one with a single observation, another with a conflicted slot.
        selected = rows[3:] + [dict(rows[4], passed=not rows[4]["passed"])]
        result = coverage.audit(schedule, map(json.dumps, selected))
        self.assertFalse(result["complete"])
        self.assertEqual(result["row_issues"], {"duplicate": 1})
        self.assertEqual(result["slots"], {"valid": 8, "missing": 3, "duplicate": 1, "invalid": 0})
        self.assertEqual(result["pairs"]["both"], 3)
        self.assertEqual(result["pairs"]["neither"], 1)
        self.assertEqual(result["pairs"]["baseline_only"] + result["pairs"]["candidate_only"], 2)
        self.assertEqual(coverage.audit(schedule, [])["pairs"]["neither"], 6)
        with self.assertRaises(ValueError):
            cmp.index_results(schedule, selected)

    def test_measurements_match_the_strict_scorer(self):
        schedule, rows = fixture()
        for field, value, issue in [
                ("repeat", True, "unexpected_observation"), ("case", [], "unexpected_observation"),
                ("arm", "Candidate", "unexpected_observation"), ("digest", "other", "identity_drift"),
                ("checksum", None, "identity_drift"), ("config_digest", "other", "identity_drift"),
                ("checks", {}, "invalid_measurement"), ("passed", 0, "invalid_measurement"),
                ("tokens", 1.5, "invalid_measurement"), ("critical", 1, "invalid_measurement"),
                ("cost_usd", float("nan"), "invalid_measurement"), ("latency_s", -1, "invalid_measurement")]:
            with self.subTest(field=field):
                changed = [dict(rows[0], **{field: value}), *rows[1:]]
                actual = coverage.audit(schedule, map(json.dumps, changed))
                self.assertEqual(actual["row_issues"], {issue: 1})
                self.assertEqual(actual["pairs"]["both"], 5)
                with self.assertRaises((ValueError, TypeError)):
                    cmp.index_results(schedule, changed)

    def test_missing_fields_and_corrupt_lines_do_not_hide_other_rows(self):
        schedule, rows = fixture()
        del rows[0]["tokens"]
        del rows[1]["checksum"]
        del rows[2]["case"]
        lines = [b"\xef\xbb\xbf\n", b"\xff", b'{"secret":1,"secret":2}', b"[]", b"{", "  "]
        result = coverage.audit(schedule, [*lines, *map(json.dumps, rows)])
        self.assertEqual(result["row_issues"], {"malformed_json": 4, "missing_measurement": 1,
                                               "missing_identity": 2})
        self.assertEqual(result["received_rows"], 16)
        self.assertEqual(result["slots"], {"valid": 9, "missing": 1, "duplicate": 0, "invalid": 2})
        self.assertNotIn("secret", json.dumps(result))

    def test_validation_and_holdout_have_no_identifiers_or_line_numbers(self):
        for split in ("validation", "holdout"):
            schedule, rows = fixture(split)
            extra = dict(rows[0], case="PRIVATE_EXTRA")
            result = coverage.audit(schedule, map(json.dumps, [*rows, extra]))
            self.assertEqual(result["pairs"]["both"], result["planned_pairs"])
            self.assertFalse(result["complete"])
            self.assertNotIn("details", result)
            for forbidden in ("PRIVATE_EXTRA", "line_number", schedule["digest"], rows[0]["case"],
                              rows[0]["checksum"], schedule["plan"]["study"]):
                self.assertNotIn(forbidden, json.dumps(result))

    def test_cli_exclusive_output_exit_codes_and_input_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schedule, rows = fixture()
            frozen = root / "schedule.json"
            observations = root / "results.jsonl"
            cmp.write_new(frozen, schedule)
            contents = "\n".join(map(json.dumps, rows))
            observations.write_text(contents, encoding="utf-8-sig")

            def run(name):
                return subprocess.run([sys.executable, coverage.__file__, frozen, observations,
                                       "--out", root / name], capture_output=True, text=True)

            self.assertEqual(run("coverage.json").returncode, 0)
            self.assertEqual(run("results.jsonl").returncode, 2)
            self.assertEqual(observations.read_text(encoding="utf-8-sig"), contents)
            observations.write_text("PRIVATE_EXTRA\n" + contents, encoding="utf-8")
            partial = run("partial.json")
            self.assertEqual(partial.returncode, 1)
            self.assertNotIn("PRIVATE_EXTRA", partial.stdout + partial.stderr)
            self.assertTrue((root / "partial.json").exists())
            schedule["runs"].reverse()
            frozen.write_text(json.dumps(schedule), encoding="utf-8")
            self.assertEqual(run("invalid.json").returncode, 2)
            self.assertFalse((root / "invalid.json").exists())


if __name__ == "__main__":
    unittest.main()
