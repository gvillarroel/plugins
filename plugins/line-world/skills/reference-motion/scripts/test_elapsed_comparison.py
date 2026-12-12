"""Regression checks for aligning local clocks without interpolating missing readings."""
import unittest

from adapt_motion import adapt
from motion_recipe import compile_recipe


def request():
    samples = (("Norte", "07:55", [("07:55", 4), ("08:05", 0), ("08:15", 2)]),
               ("Sur", "08:05", [("08:05", 4), ("08:15", None), ("08:25", 2)]))
    return {"brief": "Comparar la evolución desde cada apertura", "title": "Ocupación",
            "unit": "personas", "rows": [
                {"series": name, "origin": origin, "clock": clock, "value": value}
                for name, origin, points in samples for clock, value in points]}


class ElapsedComparisonTests(unittest.TestCase):
    def nodes(self, data):
        recipe, report = adapt(data)
        self.assertEqual(report["status"], "recipe", report)
        self.assertEqual(report["relation"], "elapsed-comparison")
        compile_recipe(recipe, {"staged-network": {}}, ["cut"])
        return recipe["scenes"][0]["props"]["nodes"]

    def test_clocks_align_on_elapsed_time_and_missing_is_distinct_from_zero(self):
        nodes = self.nodes(request())
        by_label = {n["label"]: n for n in nodes}
        zero, gap = by_label["0"], by_label["Sin dato"]
        self.assertEqual(zero["x"], gap["x"])
        self.assertEqual(zero["x"], by_label["+10 min"]["x"])
        self.assertNotEqual(zero["y"], gap["y"])
        self.assertNotEqual(zero["shape"], gap["shape"])
        self.assertEqual({n["x"] for n in nodes if n["label"] == "08:05"},
                         {by_label["+0 min"]["x"], by_label["+10 min"]["x"]})
        self.assertEqual(gap["enter"], zero["enter"])
        self.assertLess(by_label["+20 min"]["enter"][1], by_label["Ambas series pasan de 4 a 2 en 20 min."]["enter"][0])
        self.assertIn("Faltan datos para saber si coincidieron en cada medición intermedia.", by_label)
        self.assertIn("Ocupación", by_label)

    def test_observed_differences_take_precedence_even_with_another_gap(self):
        data = request()
        data["rows"][4]["value"] = 1
        data["rows"] += [{"series": "Sur", "origin": "08:05", "clock": "08:20", "value": 2}]
        nodes = self.nodes(data)
        self.assertIn("Las mediciones intermedias difieren a +10 min.", [n["label"] for n in nodes])
        self.assertNotIn("08:10", [n["label"] for n in nodes])  # No invented observation clock at Norte +15.

    def test_field_mapping_units_and_row_order(self):
        data = request()
        data.pop("unit")
        data["fields"] = {"series":"Grupo", "origin":"Comienzo", "clock":"Medida a", "value":"Conteo", "unit":"Ud"}
        data["rows"] = [{"Grupo": r["series"], "Comienzo": r["origin"], "Medida a":r["clock"],
                         "Conteo":r["value"], "Ud":"personas"} for r in reversed(data["rows"])]
        nodes = self.nodes(data)
        self.assertEqual([n["label"] for n in nodes if n["id"].startswith("elapsed-")],
                         ["+0 min", "+10 min", "+20 min"])

    def test_malformed_clocks_duplicate_measurements_and_units_route_with_a_reason(self):
        for edit in ({"origin":"23:59"}, {"origin":"07:54"}, {"clock":"7:55"},
                     {"clock":"08:05"}, {"clock":"09:60"}, {"value":"NaN"}, {"value":True}):
            with self.subTest(edit=edit):
                data = request()
                data["rows"][0].update(edit)
                recipe, report = adapt(data)
                self.assertIsNone(recipe)
                self.assertEqual(report["status"], "specialist")
                self.assertTrue(report["question"])
        data = request()
        for row in data["rows"]:
            row["unit"] = "litros" if row["series"] == "Sur" else "personas"
        self.assertIsNone(adapt(data)[0])


if __name__ == "__main__":
    unittest.main()
