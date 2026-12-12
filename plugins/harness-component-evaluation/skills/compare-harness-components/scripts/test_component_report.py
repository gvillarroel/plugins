"""Check English briefs, their reading order and the boundary with private evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from pypdf import PdfReader

import compare_components as cmp
from component_report import write_reports


def example(kind="plugin", alpha=0.05, related=False):
    plan = cmp.read_json((cmp.EXAMPLES / f"{kind}.json").read_bytes())
    plan["gates"]["alpha"] = alpha
    if related:
        plan["cases"][0]["family"] = plan["cases"][1]["family"]
    schedule = cmp.make_schedule(plan)
    summary = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
    summary["trace"] = "PRIVATE_PROMPT"
    return summary


class ComponentReportTests(unittest.TestCase):
    def render(self, summary, pages=1):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "preview"
            write_reports(summary, folder)
            markdown = (folder / "report.md").read_text(encoding="utf-8")
            self.chart = ElementTree.parse(folder / "reliability.svg").getroot()
            self.assertIn("](reliability.svg)", markdown)
            pdf = PdfReader(folder / "report.pdf", strict=True)
            if pages is None:
                self.assertGreater(len(pdf.pages), 1)
            else:
                self.assertEqual(len(pdf.pages), pages)
            return markdown, " ".join(" ".join(page.extract_text() for page in pdf.pages).split())

    def test_displayed_exact_test_preserves_threshold_relation(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        plan["cases"] = [dict(id=f"t{i}", family=f"f{i}", checksum=f"{i:064x}", suite="capability")
                         for i in range(32)]
        schedule = cmp.make_schedule(plan)
        rows = list(cmp.demo_rows(schedule))
        for row in rows:
            row["passed"] = (int(row["case"][1:]) < 22) == (row["arm"] == "candidate")
        summary = cmp.compare(schedule, rows)
        self.assertGreater(summary["p_value"], 0.05)
        self.assertLess(summary["p_value"], 0.0505)
        for text in self.render(summary):
            self.assertIn("p = 0.0501 (threshold 0.05)", text)

    def test_overview_precedes_breakdown_and_evidence(self):
        data = example()
        md, pdf = self.render(data)
        for text in (md, pdf):
            self.assertEqual(text.count("Synthetic example"), 1)
            order = ("Plugin off vs. Plugin on",
                     "Tasks passed on every attempt", "5 of 12", "41.7%", "11 of 12", "91.7%",
                     "+50.0 percentage points", "95% confidence interval", "+13.6 to +74.6 pp",
                     "±1 SD ranges do not overlap", "Task outcomes", "Direct queries",
                     "Failures across 36 paired attempts", "Correct tool and arguments",
                     "Mean cost per attempt", "0.01665", "0.01865", "Evaluation details",
                     "Development set", data["model"], "Exact McNemar test", "p = 0.031")
            positions = [text.index(item) for item in order]
            self.assertEqual(positions, sorted(positions))
            opening = text.split("Tasks passed on every attempt")[0]
            for detail in ("attempts", "families", "p =", "USD", "%", "tokens", data["model"]):
                self.assertNotIn(detail, opening)
            for private in (data["trace"], data["digest"][:12], data["evidence_digest"][:12],
                            data["hypothesis"], data["study"]):
                self.assertNotIn(private, text)
        self.assertIn("#9e1b32", md)

    def test_escaping_and_missing_usage(self):
        data = example(related=True)
        data.update(synthetic=False, checks=[])
        data["breakdown"]["checks"] = []
        data["baseline"].update(label="A | <img> [b](url)", tokens=None)
        md, pdf = self.render(data)
        self.assertIn(r"A \| &lt;img&gt; \[b\](url)", md)
        self.assertIn("A | <img> [b](url)", pdf)
        self.assertFalse(self.chart.findall("{*}line"))
        self.assertFalse(self.chart.findall("{*}img"))
        for text in (md, pdf):
            self.assertIn("Several tasks share a family", text)
            self.assertIn("confidence interval and SD unavailable", text)
            self.assertNotIn("ranges overlap", text)
            self.assertIn("N/A", text)
            self.assertNotIn("Synthetic example", text)
            self.assertNotIn("Correct tool and arguments", text)

    def test_partial_coverage_is_distinct_from_unmeasured_usage(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        schedule = cmp.make_schedule(plan)
        rows = list(cmp.demo_rows(schedule))
        for row in rows:
            row["latency_s"] = None
            if row["repeat"] == 1:
                row["tokens"] = None
            if row["arm"] == "candidate" and row["case"] == "t01":
                row["cost_usd"] = None
        data = cmp.compare(schedule, rows)
        self.assertIsNone(data["candidate"]["cost_usd"])
        self.assertFalse(data["meets_gates"])
        for text in self.render(data):
            self.assertIn("Neither configuration recorded latency.", text)
            self.assertIn("tokens 24/36 and 24/36", text)
            self.assertIn("cost 36/36 and 33/36", text)
            self.assertNotIn("Mean tokens", text)

    def test_singletons_and_private_splits_suppress_whole_partitions(self):
        for field in ("category", "suite", "split"):
            plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
            if field == "category":
                plan["cases"][0]["category"] = "Sensitive singleton"
            elif field == "suite":
                for i, case in enumerate(plan["cases"]):
                    case["suite"] = "capability" if i else "regression"
            schedule = cmp.make_schedule(plan)
            data = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
            if field == "split":
                data["split"] = "holdout"  # Even with precomputed development groups.
            for text in self.render(data):
                self.assertNotIn("On the regression suite", text)
                self.assertNotIn("Sensitive singleton", text)
                self.assertEqual("Missing filters" in text, field == "suite")
                self.assertIn("All tasks", text)

    def test_regression_note_cannot_expose_one_task_by_subtracting_groups(self):
        for regression, visible in ((3, False), (4, False), (5, False), (6, True), (7, False), (9, False)):
            plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
            for i, case in enumerate(plan["cases"]):
                case.update(category=f"Group {i // 4}", suite="regression" if i < regression else "capability")
            schedule = cmp.make_schedule(plan)
            data = cmp.compare(schedule, list(cmp.demo_rows(schedule)))
            for text in self.render(data):
                self.assertIn("Group 0", text)
                self.assertEqual("On the regression suite" in text, visible)
        for text in self.render(example("harness")):
            self.assertNotIn("On the regression suite", text)

    def test_whiskers_match_rates_and_predeclared_confidence(self):
        data = example("harness", alpha=0.1)
        md, pdf = self.render(data)
        for text in (md, pdf):
            self.assertIn("90% confidence interval", text)
            self.assertIn("ranges overlap from 53.1% to 72.6%", text)
            self.assertIn("14.2 pp", text)
            self.assertIn("13.6 pp", text)
        lines = [line for line in self.chart.findall("{*}line")
                 if line.get("stroke") == "#1c1c1c" and line.get("y1") == line.get("y2")]
        tracks = [rect for rect in self.chart.findall("{*}rect") if rect.get("fill") == "#e7e7e7"]
        self.assertEqual((len(lines), len(tracks)), (2, 2))
        for arm, line, track in zip(cmp.ARMS, lines, tracks):
            rate, sd = data[arm]["reliable"], data[arm]["rate_bootstrap_sd"]
            for field, expected in (("x1", rate - sd), ("x2", rate + sd)):
                self.assertAlmostEqual((float(line.get(field)) - float(track.get("x"))) /
                                       float(track.get("width")), expected)
        self.assertNotIn(data["trace"], ElementTree.tostring(self.chart, encoding="unicode"))

    def test_narrow_sd_overlap_does_not_collapse_to_one_point(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        plan.update(repeats=1, cases=[dict(id=f"t{i}", family=f"f{i}", checksum=f"{i:064x}", suite="capability")
                                      for i in range(34)])
        schedule = cmp.make_schedule(plan)
        rows = [dict(r, passed=int(r["case"][1:]) < (3 if r["arm"] == "baseline" else 7))
                for r in cmp.demo_rows(schedule)]
        for text in self.render(cmp.compare(schedule, rows)):
            self.assertIn("ranges overlap from 13.65% to 13.69%", text)

    def test_render_refuses_an_existing_file_before_writing_other_formats(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "report.pdf").write_bytes(b"preserve")
            with self.assertRaises(FileExistsError):
                write_reports(example(), folder)
            self.assertEqual((folder / "report.pdf").read_bytes(), b"preserve")
            self.assertFalse((folder / "report.md").exists())

    def test_no_variation_still_has_uncertainty(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        schedule = cmp.make_schedule(plan)
        data = cmp.compare(schedule, [dict(r, passed=True) for r in cmp.demo_rows(schedule)])
        for text in self.render(data):
            self.assertIn("Zero SD", text)
            self.assertIn("-24.2 to +24.2 pp", text)

    def test_small_sample_does_not_override_exact_test(self):
        plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
        schedule = cmp.make_schedule(plan)
        rows = [dict(r, passed=r["case"] <= ("t09" if r["arm"] == "candidate" else "t05"))
                for r in cmp.demo_rows(schedule)]
        data = cmp.compare(schedule, rows)
        self.assertEqual(data["p_value"], 0.125)
        self.assertFalse(data["meets_gates"])
        for text in self.render(data):
            self.assertIn("The interval and the exact test differ", text)

    def test_no_advice_or_hidden_fields_even_for_legacy_summaries(self):
        for kind in ("harness", "plugin"):
            data = example(kind)
            data.update(next_step="ADVICE", decision="VERDICT", takeaway="OPINION",
                        limits=["secret gate"], gate_findings=["audit marker"])
            md, pdf = self.render(data)
            for text in (md, pdf, ElementTree.tostring(self.chart, encoding="unicode")):
                for phrase in ("ADVICE", "VERDICT", "OPINION", "secret gate", "audit marker", "Keep Codex",
                               "Next step", "Proceed to validation", "recommend", "winner", "decision"):
                    self.assertNotIn(phrase, text)
        self.assertIn("| All tasks | 12 | 5 | 0 | 6 | 1 |", md)
        self.assertIn("| Correct tool and arguments | 2 | 12 | 0 | 22 |", md)

    def test_exclusive_successes_and_failure_direction(self):
        md, pdf = self.render(example("harness"))
        for row in ("| All tasks | 12 | 6 | 1 | 2 | 3 |", "| File editing | 4 | 2 | 1 | 0 | 1 |",
                    "| Tool use | 4 | 2 | 0 | 1 | 1 |", "| Task completion | 8 | 6 | 3 | 19 |",
                    "| Evidence-backed answer | 3 | 2 | 1 | 30 |"):
            self.assertIn(row, md)
            self.assertIn(" ".join(row.replace("|", " ").split()), pdf)

    def test_small_latencies_keep_a_shared_readable_unit(self):
        for a, b, expected in ((0.000002, 0.000009, "+7.0 µs"), (0.02, 0.035, "+15.0 ms"),
                               (0.8, 1.2, "+0.4 s")):
            data = example()
            data["baseline"]["p95_s"] = a
            data["candidate"]["p95_s"] = b
            data["model"] = "none"
            for text in self.render(data):
                self.assertIn(expected, text)
                self.assertIn("No model was used.", text)

    def test_long_tables_wrap_and_continue_on_readable_pages(self):
        data = example()
        data.update(study="x" * 48, model="m" * 48, hypothesis="H" * 150, p_value=0.0009)
        data["breakdown"]["categories"] = [
            dict(data["breakdown"]["categories"][0], label=f"Category {i:03d} with additional text")
            for i in range(65)]
        data["baseline"]["label"] = "A" * 32
        data["candidate"]["label"] = "B" * 32
        md, pdf = self.render(data, pages=None)
        for text in (md, pdf):
            self.assertLess(text.index("All tasks"), text.index("Task completion"))
            self.assertLess(text.index("Critical failure"), text.index("Category 000"))
            self.assertLess(text.index("Category 064"), text.index("Evaluation details"))
        for token in ("Category 000", "Category 064", "p < 0.001", "Evaluation details"):
            self.assertIn(token, pdf)
        self.assertNotIn(data["digest"][:12], pdf)


if __name__ == "__main__":
    unittest.main()
