"""Exercise file formats, decimal ambiguity and units before a graphics producer runs."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from adapt_motion import adapt
from measured_comparison import measured_chart
from recommend_motion import (main, measurement_value, number_value, read_records, recommend,
                              source_numbers)


class SourceNumbers(unittest.TestCase):
    def test_ambiguous_strings_need_the_source_convention(self):
        for text, english, spanish in (("1,234", 1234, 1.234), ("1.234", 1.234, 1234),
                                        ("-25,000", -25000, -25)):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "sourceLocale"):
                    number_value(text)
                self.assertEqual(number_value(text, "en-US"), english)
                self.assertEqual(number_value(text, "es-ES"), spanish)
        self.assertEqual(number_value("1,234.56", "es-MX"), 1234.56)
        self.assertEqual(number_value("1.234,56", "es-CL"), 1234.56)
        self.assertEqual(measurement_value("1,234 %", "%", "es-ES"), 1.234)
        self.assertIsNone(measurement_value("1,234 %", "kg", "es-ES"))

    def test_unambiguous_numbers_keep_their_scale(self):
        for text, expected in (("0,125", .125), ("0.125", .125), ("-12,5", -12.5),
                               ("1,234.56", 1234.56), ("1.234,56", 1234.56),
                               ("1,234,567", 1234567), ("1.234.567", 1234567),
                               ("1 234", 1234), ("1\u202f234,50", 1234.5),
                               ("−1\u00a0234.5", -1234.5), ("1.2e-3", .0012)):
            self.assertEqual(number_value(text), expected, text)
        for value in (None, False, True, float("inf"), "NA", "pending", "1e900"):
            self.assertIsNone(number_value(value))

    def test_invalid_groups_and_unsupported_conventions(self):
        for text, locale in (("1,23.50", "en-US"), ("1.23,50", "es-ES"),
                             ("1,234.50", "es-ES"), ("1.234,50", "en-US"),
                             ("1..234", None), ("12,34,567", None), ("1 2", None)):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "separadores"):
                number_value(text, locale)
        for locale in ("en-XX", "es-XX", "en_US", "bogus", 3, []):
            with self.subTest(locale=locale), self.assertRaisesRegex(ValueError, "sourceLocale"):
                recommend("Compare routes", source_locale=locale)

    def test_nested_scopes_reset_after_failure_and_never_use_the_display_locale(self):
        @source_numbers
        def read(req):
            if req.get("nested"):
                self.assertEqual(read(dict(sourceLocale="es-ES")), 1.234)
                with self.assertRaisesRegex(ValueError, "separadores"):
                    read(dict(sourceLocale="es-ES", text="1,234.50"))
            return number_value(req.get("text", "1,234"))

        self.assertEqual(read(dict(sourceLocale="en-US", nested=True)), 1234)
        with self.assertRaisesRegex(ValueError, "ambiguo"):
            read(dict(locale="en-US"))
        with self.assertRaisesRegex(ValueError, "sourceLocale"):
            read(dict(sourceLocale=None))

    def test_csv_cli_and_json_records_retain_ids_native_numbers_and_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ventas.csv"
            for text, locale in (('date,value\n2026-01-01,"1,234"\n2026-01-02,"1,010"\n', "en-US"),
                                 ("date;value\n2026-01-01;1.234\n2026-01-02;1.010\n", "es-ES")):
                path.write_text(text, encoding="utf-8-sig")
                with self.assertRaisesRegex(ValueError, "sourceLocale"):
                    recommend(rows=read_records(path))
                with redirect_stdout(io.StringIO()) as output:
                    main(["--data", str(path), "--source-locale", locale, "--json"])
                self.assertEqual(json.loads(output.getvalue())["data_profile"]["measures"], ["value"])
                self.assertEqual([number_value(row["value"], locale) for row in read_records(path)], [1234, 1010])
            path = Path(tmp) / "ventas.json"
            rows = [{"id": "001", "category": "1,234", "value": 1.234},
                    {"id": "002", "category": "1.234", "value": 1000}]
            path.write_text(json.dumps(rows), encoding="utf-8")
            records = read_records(path)
            result = recommend(rows=records, source_locale="es-ES")
            self.assertEqual(result["data_profile"]["measures"], ["value"])
            self.assertEqual(records, rows)
            self.assertEqual(number_value(records[0]["value"], "es-ES"), 1.234)

    def test_csv_needs_explicit_cells_for_gaps_and_quoted_commas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sales.csv"
            for line in ("A,1,234", "A"):
                path.write_text(f"category,value\n{line}\nB,2\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "CSV"):
                    read_records(path)
            path.write_text("category,value\nA,\nB,0\n", encoding="utf-8")
            self.assertEqual([r["value"] for r in read_records(path)], ["", "0"])

    def test_video_briefs_use_the_source_format_and_keep_auditable_rows(self):
        rows = [dict(date="2026-01-01", value="1,234"), dict(date="2026-01-02", value="1,010")]
        request = dict(brief="Animate daily sales in English", intent="trend", rows=rows,
                       unit="USD", locale="en-US")
        for locale, expected in (("en-US", [1234, 1010]), ("es-ES", [1.234, 1.01])):
            chart = adapt(dict(request, sourceLocale=locale))[1]["d3_chart"]
            self.assertEqual(chart["locale"], "en-US")
            self.assertEqual([r["value"] for r in chart["observations"]], expected)
            self.assertEqual([r["sourceRow"] for r in chart["observations"]], rows)
        with self.assertRaisesRegex(ValueError, "sourceLocale"):
            adapt(request)
        with self.assertRaisesRegex(ValueError, "sourceLocale"):
            adapt(dict(request, sourceLocale="es-XX"))

    def test_count_and_paired_formats_are_independent_of_the_output(self):
        fields = {role: role for role in ("category", "numerator", "denominator")}
        rows = [dict(category="A", numerator="1,234", denominator="2,468"),
                dict(category="B", numerator="1,010", denominator="4,040")]
        request = dict(sourceLocale="en-US", locale="es-ES")
        chart = measured_chart(rows, fields, request, "pooled-rate")
        self.assertEqual([r["numerator"] for r in chart["records"]], [1234, 1010])
        self.assertEqual([r["value"] for r in chart["records"]], [50, 25])
        self.assertEqual(chart["locale"], "es-ES")
        fields = {role: role for role in ("item", "before", "after", "unit")}
        rows = [dict(item="A", before="1.234,50", after="1.400", unit=" kg "),
                dict(item="B", before="0", after=None, unit="kg")]
        request = dict(sourceLocale="es-ES", locale="en-US", unit="kg")
        chart = measured_chart(rows, fields, request, "paired-change")
        self.assertEqual((chart["unit"], chart["locale"]), ("kg", "en-US"))
        self.assertEqual([(r["before"], r["after"]) for r in chart["records"]], [(1234.5, 1400), (0, None)])
        with self.assertRaisesRegex(ValueError, "unidad"):
            measured_chart(rows, fields, {**request, "unit": "g"}, "paired-change")

    def test_rates_validate_all_source_units_including_the_brief(self):
        fields = {role: role for role in ("category", "numerator", "denominator", "unit")}
        rows = [dict(category=label, numerator=2, denominator=4, unit="people") for label in ("A", "B")]
        for relation in ("pooled-rate", "rate-comparison"):
            for row_unit, brief_unit in (("people", "cars"), ("cars", "people"), ("People", "people"),
                                         (None, "people"), (" ", "people"), ("NA", "people")):
                source = [rows[0], dict(rows[1], unit=row_unit)]
                with self.subTest(relation=relation, unit=row_unit), self.assertRaisesRegex(ValueError, "unidad"):
                    measured_chart(source, fields, dict(unit=brief_unit), relation)
            chart = measured_chart(rows, fields, dict(unit=" people "), relation)
            self.assertEqual(chart["unit"], "%")
        conflict = [rows[0], dict(rows[1], unit="cars")]
        result = recommend(rows=conflict, intent="pooled-rate")
        self.assertEqual(result["decision"], "insufficient")
        self.assertIn("unidad", result["question"])
        for request in (dict(rows=rows, unit="cars", intent="pooled-rate"), dict(rows=conflict)):
            recipe, report = adapt(request)
            self.assertIsNone(recipe)
            self.assertNotIn("d3_chart", report)
            self.assertIn("unidad", report["question"])


if __name__ == "__main__":
    unittest.main()
