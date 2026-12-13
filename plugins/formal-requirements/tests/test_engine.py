"""Exercise the formal model independently of the transport and external compilers."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from engine import Analysis, analyze
from model import Draft, Query, generate


def model(*rules, **fields):
    return generate(Draft(title="Counter", variables={"n": "int", "ready": "bool"},
                          requirements=list(rules), **fields))


def machine(guard, update, start=0):
    return model({"id": "LIMIT", "must": "n <= 1"},
                 initial={"n": start, "ready": True},
                 actions=[{"id": "STEP", "when": guard, "set": {"n": update}}])


class EngineTests(unittest.TestCase):
    def test_three_way_conflict_blocks_entailment(self):
        spec = model({"id": "X", "must": "ready"}, {"id": "Y", "must": "n > 0"},
                     assumptions=[{"id": "Z", "when": "ready", "must": "n <= 0"}])
        for result in [analyze(spec, "validate"),
                       analyze(spec, "query", Query(expect="entailed", expr="False"))]:
            self.assertEqual(result["status"], "inconsistent")
            self.assertCountEqual(result["conflict"], ["X", "Y", "Z"])

    def test_unreachable_premise(self):
        spec = model({"id": "A", "must": "not ready"},
                     {"id": "B", "when": "ready", "must": "n == 1"},
                     checks=[{"id": "C", "when": "ready", "expect": "entailed", "expr": "False"}])
        result = analyze(spec, "validate")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["vacuous"], [{"id": "B", "conflict": ["A"]}])
        self.assertEqual(result["checks"][0]["status"], "vacuous")

    def test_snapshot_queries_and_counterexample_to_converse(self):
        spec = model({"when": "ready", "must": "n > 0"})
        engine = Analysis(spec)
        result = engine.query(Query(expect="possible", expr="ready and n == 1"))
        self.assertEqual(result["witness"], {"ready": True, "n": 1})
        for expect, expr in [("impossible", "ready and n <= 0"), ("entailed", "not ready or n >= 1")]:
            self.assertEqual(engine.query(Query(expect=expect, expr=expr))["status"], "passed")
        result = engine.query(Query(expect="entailed", when="n == 1", expr="ready"))
        self.assertEqual(result["counterexample"], {"ready": False, "n": 1})

    def test_reject_bad_expressions_and_collisions(self):
        for expr in ["unknown", "n", "ready == 1", "n + True > 0", "n < 1 < 2", "abs(n) > 1",
                     "n * 2 > 1", "not ready # ignored", "n == 0xA", "n > 9007199254740992"]:
            with self.subTest(expr=expr), self.assertRaises(ValueError):
                model({"must": expr})
        with self.assertRaisesRegex(ValueError, "duplicate id"):
            model({"id": "R", "must": "ready"}, assumptions=[{"id": "R", "must": "ready"}])
        for update, start in [("ready", 0), ("1", True)]:
            with self.assertRaises(ValueError):
                machine("ready", update, start)

    def test_coverage_finds_implicit_hole_in_consistent_rules(self):
        spec = model({"id": "A", "when": "n >= 1", "must": "ready"},
                     {"id": "B", "when": "n <= 1", "must": "not ready"}, inputs=["n"])
        result = analyze(spec, "validate")
        self.assertEqual(result["vacuous"], [])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["coverage"]["inputs"], {"n": 1})
        self.assertCountEqual(result["coverage"]["conflict"], ["A", "B"])

    def test_coverage_respects_environment_and_quantifies_integer_outputs(self):
        spec = model({"when": "ready", "must": "n == 4"}, inputs=["ready"],
                     assumptions=[{"must": "n >= 0"}])
        self.assertEqual(analyze(spec, "validate")["coverage"]["status"], "passed")
        constrained = model({"must": "n > 0"}, inputs=["n"], assumptions=[{"must": "n >= 1"}])
        self.assertEqual(analyze(constrained, "validate")["status"], "passed")
        for names in [["typo"], ["n", "n"]]:
            with self.assertRaisesRegex(ValueError, "inputs"):
                model({"must": "ready"}, inputs=names)

    def test_reject_ambiguous_keys(self):
        with self.assertRaises(ValueError):
            Draft(title="keys", variables={" n": "bool", "n": "int"}, requirements=[{"must": "n == 1"}])

    def test_budget_expiry_is_inconclusive(self):
        spec = model({"must": "ready"})
        with patch("engine.time.monotonic", side_effect=[0, 16]):
            self.assertEqual(analyze(spec, "validate")["status"], "inconclusive")

    def test_shortest_trace_keeps_unassigned_fields(self):
        spec = machine("ready", "n + 1")
        self.assertEqual(analyze(spec, "trace", 1)["status"], "no_violation_within_bound")
        result = analyze(spec, "trace", 6)
        self.assertEqual(result["steps"], 2)
        self.assertEqual(result["violated"], ["LIMIT"])
        self.assertEqual(result["trace"][-1], {"action": "STEP", "state": {"n": 2, "ready": True}})

    def test_initial_state_checked_without_assuming_invariants(self):
        spec = machine("n < 1", "n + 1", start=2)
        self.assertEqual(analyze(spec, "validate")["induction"]["initial"]["status"], "failed")
        self.assertEqual(analyze(spec, "trace", 0)["steps"], 0)

    def test_inductive_counterexample_need_not_be_reachable(self):
        spec = machine("n == 1", "n + 1")
        action = analyze(spec, "validate")["induction"]["actions"][0]
        self.assertEqual(action["before"]["n"], 1)
        self.assertEqual(action["after"]["n"], 2)
        self.assertEqual(analyze(spec, "trace", 5)["status"], "no_violation_within_bound")

    def test_simultaneous_assignments_and_preservation(self):
        spec = model({"must": "ready == (n == 0)"}, initial={"n": 0, "ready": True},
                     actions=[{"id": "INC", "when": "ready",
                               "set": {"n": "n + 1", "ready": "n != 0"}}])
        self.assertEqual(analyze(spec, "validate")["status"], "passed")


if __name__ == "__main__":
    unittest.main()
