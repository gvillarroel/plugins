"""Check Dafny export, including actual proof outcomes when Dafny 4 is installed."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from dafny_export import export_dafny


def reservation():
    return {
        "title": "Reservation",
        "variables": {"available": "int", "taken": "int", "open": "bool"},
        "assumptions": [
            {"id": "A1", "text": "Counts are nonnegative.",
             "must": "available >= 0 and taken >= 0"},
        ],
        "requirements": [
            {"id": "REQ-1", "text": "Keep two places.", "must": "available + taken == 2"},
            {"id": "REQ_1", "text": "Close when full.", "when": "taken == 2",
             "must": "not open"},
        ],
        "initial": {"available": 2, "taken": 0, "open": True},
        "actions": [
            {"id": "BOOK", "when": "available > 0",
             "set": {"available": "available - 1", "taken": "taken + 1",
                     "open": "available > 1"}},
        ],
    }


class DafnyTests(unittest.TestCase):
    def test_contracts_and_traceability(self):
        spec = reservation()
        code = export_dafny(spec)
        self.assertIn("Assumption1_A1(s)", code)
        self.assertIn("Requirement1_REQ_1(s)", code)
        self.assertIn("Requirement2_REQ_1(s)", code)
        self.assertIn("// REQ-1\n", code)
        self.assertIn("(s.v_taken == 2) ==> !(s.v_open)", code)
        self.assertIn("requires (s.v_available > 0)", code)
        self.assertIn("ensures Valid(next)", code)
        self.assertIn("v_open := (s.v_available > 1)", code)
        self.assertIn("ensures Valid(s)", code)
        self.assertEqual(code, export_dafny(spec))

    def test_static_and_untrusted_prose(self):
        spec = reservation()
        del spec["initial"], spec["actions"]
        spec["requirements"][0]["text"] = "*/\nassume false;"
        code = export_dafny(spec)
        self.assertNotIn("assume", code)
        self.assertNotIn("function", code)
        self.assertIn("predicate Valid", code)
        spec["requirements"][0]["id"] = "REQ\nassume false;"
        with self.assertRaises(ValueError):
            export_dafny(spec)

    @unittest.skipUnless(shutil.which("dafny"), "Dafny 4 is optional")
    def test_verify_and_reject_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "reservation.dfy"
            spec = reservation()
            for safe in (True, False):
                if not safe:
                    del spec["actions"][0]["set"]["open"]
                path.write_text(export_dafny(spec), encoding="utf-8")
                result = subprocess.run(
                    ["dafny", "verify", str(path), "--cores", "1"],
                    capture_output=True, text=True, timeout=60,
                )
                output = result.stdout + result.stderr
                if safe:
                    self.assertEqual(result.returncode, 0, output)
                else:
                    self.assertNotEqual(result.returncode, 0, output)
                    self.assertIn("postcondition", output)


if __name__ == "__main__":
    unittest.main()
