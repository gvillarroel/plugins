import unittest

from adapt_motion import adapt
from staging_notes import read_staging


class MeasuredComparisonTests(unittest.TestCase):
    def test_rates_round_exact_counts_once_and_do_not_pool_incompatible_groups(self):
        rows = [dict(category=k, numerator=n, denominator=20000, unit="piezas")
                for k, n in (("A", 1), ("B", 3))]
        request = dict(intent="pooled-rate", rows=rows)
        chart = adapt(request)[1]["d3_chart"]
        self.assertEqual([r["value"] for r in chart["records"]], [0, 0.02])
        self.assertEqual([r["numerator"] for r in chart["records"]], [1, 3])
        rows[1]["unit"] = "personas"
        report = adapt(request)[1]
        self.assertNotIn("d3_chart", report)
        self.assertIn("unidad", report["question"])

    def test_explicit_change_question_never_uses_a_different_measure(self):
        rows = [dict(category=k, numerator=1, denominator=2) for k in ("A", "B")]
        request = dict(intent="paired-change", unit="kg", rows=rows)
        report = adapt(request)[1]
        self.assertNotIn("d3_chart", report)
        self.assertIn("before", report["question"])
        for i, row in enumerate(rows):
            row.update(item=row["category"], before=i, after=i+1)
        chart = adapt(request)[1]["d3_chart"]
        self.assertEqual(chart["encoding"], "paired-change")
        self.assertEqual([r["value"] for r in chart["records"]], [1, 2])

    def test_explicit_percentage_units_preserve_points_and_gaps(self):
        rows = [dict(fecha=f"2026-01-0{i}", valor=v)
                for i, v in enumerate(("11,5 %", None, "0%", "-1.2%"), 1)]
        request = dict(intent="trend", unit="%", rows=rows)
        chart = adapt(request)[1]["d3_chart"]
        self.assertEqual([r["value"] for r in chart["observations"]], [11.5, None, 0, -1.2])
        self.assertNotIn("d3_chart", adapt({**request, "unit": "kg"})[1])
        categories = [dict(category="A", value="2,5%"), dict(category="B", value="8 %")]
        recipe, _ = adapt(dict(intent="compare-categories", unit="%", rows=categories))
        self.assertEqual(recipe["scenes"][0]["props"]["values"], [2.5, 8])

    def test_each_rate_retains_both_source_counts_and_undefined_base(self):
        req = {"fields":{"category":"port","numerator":"late","denominator":"logged"},
               "rows":[dict(port=name, late=late, logged=logged) for name,late,logged in
                       [("A",2,5),("B",7,50),("C",0,0)]]}
        _, report = adapt(req)
        self.assertEqual([r["value"] for r in report["d3_chart"]["records"]], [40,14,None])
        self.assertEqual(report["d3_chart"]["records"][1]["denominator"], 50)
        req["rows"][0]["late"] = 9
        self.assertNotIn("d3_chart", adapt(req)[1])

    def test_paired_values_preserve_signed_zero_and_half_observed_rows(self):
        req = dict(intent="paired-change",unit="m",focus="C",
                   rows=[dict(item=k,before=a,after=b) for k,a,b in [("A",-5,0),("B",2,2),("C",None,4)]])
        chart = adapt(req)[1]["d3_chart"]
        self.assertEqual([(r["before"],r["after"]) for r in chart["records"]],[(-5,0),(2,2),(None,4)])
        self.assertEqual(chart["focus"], "r3")

    def test_pooled_decision_requires_the_counts_for_every_group(self):
        rows = [dict(category="A", numerator=1, denominator=2), dict(category="B", numerator=0, denominator=0)]
        for source in (dict(intent="pooled-rate"), dict(brief="¿Qué porcentaje recuperamos en total?")):
            report = adapt(dict(rows=rows, **source))[1]
            self.assertEqual(report["d3_chart"]["encoding"], "pooled-rate")
            self.assertEqual([r["value"] for r in report["d3_chart"]["records"]], [50, None])
        for incomplete in ([], [dict(category="A"),dict(category="B")], [rows[0], dict(rows[1], numerator=None)]):
            report = adapt(dict(intent="pooled-rate", rows=incomplete))[1]
            self.assertNotIn("d3_chart", report)
            self.assertTrue(report["question"])

    def test_concepts_with_no_supported_order(self):
        req = dict(brief="Dos opciones disponibles", concepts=["Teatro","Cine"])
        self.assertIsNone(adapt(req)[0])
        peers = adapt({**req,"conceptRelation":"peers"})[0]["scenes"][0]["props"]
        self.assertEqual(peers["edges"],[])
        self.assertEqual({n["y"] for n in peers["nodes"]},{.5})

    def test_coincident_observations_enter_together_without_a_directional_link(self):
        req=dict(concepts=["Campanada","Luz"], conceptRelation="co-occurrence",context="Durante el ensayo")
        props=adapt(req)[0]["scenes"][0]["props"]
        self.assertEqual(props["edges"],[])
        self.assertEqual(props["nodes"][0]["label"],req["context"])
        self.assertEqual([n["enter"] for n in props["nodes"][1:]],[[.18,.42],[.18,.42]])

    def test_phrases_match_the_recorded_script_order(self):
        notes=dict(claim="Subió el nivel",anchor="Orilla",poses=[
            dict(role=r,phrase=p,visual=v) for r,p,v in [
                ("context","Al principio","Orilla y nivel"),
                ("action","entró agua","Ascenso de la marca"),("result","subió","Línea de llegada")]])
        self.assertEqual(read_staging("Al principio entró agua y el nivel subió.",notes)["timing"],"script-phrases")
        with self.assertRaises(ValueError):
            read_staging("Al principio subió la escala y entró agua.",notes)


if __name__ == "__main__":
    unittest.main()
