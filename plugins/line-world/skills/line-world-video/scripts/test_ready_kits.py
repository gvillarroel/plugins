"""Check the offline shot library against both producers, without starting a browser."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
KITS = SKILL / "assets" / "kits"
PRODUCERS = [str(SKILL.parent / name / "scripts") for name in ("reference-motion", "line-world-d3")]


def request(name):
    return json.loads((KITS / f"{name}.json").read_text(encoding="utf-8"))


class ReadyKits(unittest.TestCase):
    def setUp(self):
        # The adapter imports optional producers lazily while choosing the shot.
        paths = patch.object(sys, "path", PRODUCERS + sys.path)
        paths.start()
        self.addCleanup(paths.stop)

    def test_every_kit_compiles_as_the_intended_standalone_shot(self):
        from adapt_motion import adapt
        from motion_recipe import compile_recipe
        from video_chart import check_data

        expected = {
            "flujo": "sequence", "carga": "comparison", "mejora": "paired-change",
            "entradas": "fan-in", "evento": "fan-out", "jerarquia": "hierarchy",
            "mensajes": "exchange", "grupos": "group-members", "estados": "parallel-states",
            "rango": "interval-refinement", "trayectoria": "trajectory-trace",
            "tasas": "rate-comparison", "conjunto": "pooled-rate", "tendencia": "time-series-reveal",
        }
        self.assertEqual({p.stem for p in KITS.glob("*.json")}, set(expected))
        for name, relation in expected.items():
            with self.subTest(kit=name):
                brief = request(name)
                self.assertTrue(brief["rows"])
                self.assertFalse({"data", "content", "concepts", "narration"} & brief.keys())
                recipe, report = adapt(brief)
                self.assertEqual(report["relation"], relation)
                self.assertIsNone(report["question"])
                if recipe is not None:
                    self.assertEqual(report["status"], "recipe")
                    self.assertFalse(recipe.get("assets"))
                    plan = compile_recipe(recipe, {report["artifact"]: {}}, ["cut"])
                    self.assertGreater(plan["frames"], 0)
                else:
                    self.assertEqual((report["status"], report["producer"]), ("specialist", "line-world-d3"))
                    check_data(report["d3_chart"])

    def test_order_story_preserves_stage_names_and_baseline_measurements(self):
        flow, load, change = (request(name) for name in ("flujo", "carga", "mejora"))
        stages = [row["category"] for row in load["rows"]]
        self.assertEqual([(r["source"], r["target"]) for r in flow["rows"]], list(zip(stages, stages[1:])))
        self.assertEqual(load["unit"], change["unit"])
        self.assertEqual([(r["item"], r["before"]) for r in change["rows"]],
                         [(r["category"], r["value"]) for r in load["rows"]])
        self.assertEqual(change["focus"], load["focus"])
        self.assertEqual([r["item"] for r in change["rows"] if r["before"] != r["after"]], [change["focus"]])

    def test_route_story_uses_counts_and_distinguishes_pooled_and_mean_rates(self):
        from adapt_motion import adapt
        from video_chart import pooled_summary

        rates, pooled = request("tasas"), request("conjunto")
        self.assertEqual(rates["rows"], pooled["rows"])
        summary = pooled_summary(adapt(pooled)[1]["d3_chart"])
        self.assertEqual((summary["result"], summary["mean"]), (84, 85))

    def test_missing_reading_stays_between_observed_points_and_zero_is_real(self):
        from adapt_motion import adapt

        brief = request("tendencia")
        chart = adapt(brief)[1]["d3_chart"]
        self.assertEqual(chart["observations"], [{**row,"sourceRow":row} for row in brief["rows"]])
        self.assertEqual(chart["timeUnit"], brief["timeUnit"])
        self.assertEqual([p["t"] for p in chart["observations"] if p["value"] is None], [20])
        self.assertEqual([p["t"] for p in chart["observations"] if p["value"] == 0], [0, 60])


if __name__ == "__main__":
    unittest.main()
