"""Check the standalone Quint export, optionally exercising a local Quint CLI."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from expressions import render_expression
from quint_export import export_quint


def counter():
    return {
        "title": "Counter",
        "variables": {"step": "int", "done": "bool", "limit": "int"},
        "initial": {"step": -1, "done": False, "limit": 0},
        "actions": [{
            "id": "STEP-1", "when": "not done and step < limit",
            "set": {"step": "step + 1", "done": "step == limit - 1"},
        }],
        "assumptions": [{"id": "A-1", "text": "Fixed limit", "must": "limit == 0"}],
        "requirements": [{
            "id": "R-1", "text": "Stop at the limit", "when": "done", "must": "step == limit",
        }],
    }


class QuintTests(unittest.TestCase):
    def test_invariants_guards_and_frame(self):
        spec = counter()
        spec["title"] = spec["requirements"][0]["text"] = "injected\n} module other {"
        code = export_quint(spec)
        self.assertNotIn("injected", code)
        self.assertIn("var v_step: int", code)
        self.assertIn("(not(v_done) and (v_step < v_limit))", code)
        self.assertIn("v_done' = (v_step == (v_limit - 1))", code)
        self.assertIn("v_limit' = v_limit", code.split("action stutter")[0])
        self.assertIn("action step = any { move_1, stutter }", code)
        self.assertIn("val rule_1 = (v_limit == 0)", code)
        self.assertIn("val rule_2 = (v_done implies (v_step == v_limit))", code)
        self.assertIn("invariant allRules = and { rule_1, rule_2 }", code)
        for identifier in ("A-1", "R-1", "STEP-1"):
            self.assertIn(identifier, code)
        spec["variables"] = dict(reversed(spec["variables"].items()))
        self.assertEqual(export_quint(spec), code)

    def test_reject_static_and_unsupported_input(self):
        spec = counter()
        del spec["actions"], spec["initial"]
        with self.assertRaisesRegex(ValueError, "initial"):
            export_quint(spec)
        for expression in ("f()", "1 < x < 2", "a.b", "2 * x", "'text'", "3.5"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                render_expression(expression, target="quint")
        spec = counter()
        spec["actions"][0]["id"] = "X\n} module other {"
        with self.assertRaises(ValueError):
            export_quint(spec)

    def test_expression_grouping(self):
        self.assertEqual(
            render_expression("not x or y and a - (b - c) != -2", target="quint"),
            "(not(v_x) or (v_y and ((v_a - (v_b - v_c)) != (-2))))",
        )

    @unittest.skipUnless(shutil.which("quint"), "optional Quint CLI is absent")
    def test_executable_models(self):
        with tempfile.TemporaryDirectory() as folder:
            model = Path(folder) / "Requirements.qnt"
            spec = counter()
            for delta, expected in [(1, "No violation found"), (2, "Invariant violated")]:
                spec["actions"][0]["set"]["step"] = f"step + {delta}"
                model.write_text(export_quint(spec), encoding="utf-8")
                result = subprocess.run(
                    ["quint", "run", model.name, "--backend=typescript", "--seed=42",
                     "--max-samples=20", "--max-steps=5", "--invariant=allRules"],
                    cwd=folder, capture_output=True, text=True, timeout=45,
                )
                self.assertEqual(result.returncode == 0, delta == 1, result.stderr)
                self.assertIn(expected, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
