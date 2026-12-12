"""Check that the local example measures actual calls on the scheduled fixtures."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import compare_components as cmp
import example_normalizers as example


class NormalizerTests(unittest.TestCase):
    def test_complete_run_uses_standard_outputs_and_preserves_evidence(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "measured"
            example.run_example(folder)
            schedule = cmp.read_json((folder / "schedule.json").read_bytes())
            raw = (folder / "results.jsonl").read_bytes()
            rows = [cmp.read_json(line) for line in raw.splitlines()]
            self.assertEqual(len(rows), 20)
            self.assertTrue(all(r["latency_s"] >= 0 and r["tokens"] is None and r["cost_usd"] is None
                                for r in rows))
            summary = cmp.compare(schedule, rows)
            self.assertEqual(summary, cmp.read_json((folder / "summary.json").read_bytes()))
            self.assertFalse(summary["synthetic"])
            self.assertEqual(summary["model"], "none")
            self.assertEqual((summary["baseline"]["reliable"], summary["candidate"]["reliable"]), (0.5, 0.7))
            self.assertEqual(summary["p_value"], 0.625)
            counts = summary["breakdown"]["overall"]
            self.assertEqual([counts[k] for k in ("both", "baseline_only", "candidate_only", "neither")],
                             [4, 1, 3, 2])
            self.assertEqual(len(summary["breakdown"]["categories"]), 4)
            self.assertIn("](reliability.svg)", (folder / "report.md").read_text(encoding="utf-8"))
            self.assertTrue((folder / "report.pdf").read_bytes().startswith(b"%PDF"))
            with self.assertRaises(FileExistsError):
                example.run_example(folder)
            self.assertEqual(raw, (folder / "results.jsonl").read_bytes())

    def test_replacing_a_function_changes_its_digest_and_actual_results(self):
        original = example.plan()
        calls = []

        def empty(text):
            calls.append(text)
            return ""

        with patch.dict(example.NORMALIZERS, candidate=empty):
            schedule = cmp.make_schedule(example.plan())
            self.assertNotEqual(original["candidate"], schedule["plan"]["candidate"])
            rows = [example.measure(run, schedule["plan"]["controls"]) for run in schedule["runs"]]
            self.assertCountEqual(calls, [task.input for task in example.FIXTURES.values()])
            self.assertEqual(cmp.compare(schedule, rows)["candidate"]["critical"], 9)

    def test_changed_reference_and_swapped_function_are_rejected(self):
        schedule = cmp.make_schedule(example.plan())
        run = next(r for r in schedule["runs"] if r["arm"] == "candidate" and r["case"] == "t07")
        controls = schedule["plan"]["controls"]
        row = example.measure(run, controls)
        self.assertFalse(row["passed"])
        self.assertEqual(row["checks"], {"breaks": False, "spacing": True, "punctuation": True})
        with patch.dict(example.FIXTURES, t07=example.FIXTURES["t07"]._replace(expected="changed")):
            with self.assertRaisesRegex(ValueError, "Fixture changed"):
                example.measure(run, controls)
        with patch.dict(example.NORMALIZERS, candidate=example.trim_edges):
            with self.assertRaisesRegex(ValueError, "Configuration changed"):
                example.measure(run, controls)


if __name__ == "__main__":
    unittest.main()
