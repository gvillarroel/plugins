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
    def render(self, summary):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "preview"
            write_reports(summary, folder)
            markdown = (folder / "report.md").read_text(encoding="utf-8")
            self.chart = ElementTree.parse(folder / "reliability.svg").getroot()
            self.assertIn("](reliability.svg)", markdown)
            pdf = PdfReader(folder / "report.pdf", strict=True)
            self.assertEqual(len(pdf.pages), 1)
            return markdown, " ".join(pdf.pages[0].extract_text().split())

    def test_overview_precedes_breakdown_and_evidence(self):
        data = example()
        md, pdf = self.render(data)
        for text in (md, pdf):
            self.assertEqual(text.count("Synthetic example"), 1)
            self.assertEqual(text.count(data["decision"]), 1)
            order = ("Plugin off vs. Plugin on", "Proceed to validation", data["takeaway"],
                     "Tasks passed on every attempt", "5 of 12", "41.7%", "11 of 12", "91.7%",
                     "±1 SD ranges do not overlap", "+50.0 percentage points",
                     "95% confidence interval", "+13.6 to +74.6 pp", "Performance breakdown", "Correct tool and arguments",
                     "Mean cost per attempt", "0.01665", "0.01865", "Evaluation details",
                     "Development set", data["model"], "Exact McNemar test", "p = 0.031", "Next step")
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
            self.assertIn("The exact test governs the decision", text)

    def test_full_length_with_four_criteria(self):
        data = example()
        data.update(study="x" * 48, model="m" * 48, limits=["R" * 110] * 3,
                    next_step="N" * 146 + " end", hypothesis="H" * 150, p_value=0.0009,
                    checks=[{"label": "C" * 40, "baseline": 0.9, "candidate": 0.98}] * 4)
        data["baseline"]["label"] = "A" * 32
        data["candidate"]["label"] = "B" * 32
        _, pdf = self.render(data)
        self.assertIn("p < 0.001", pdf)
        self.assertIn("end", pdf)
        self.assertNotIn(data["digest"][:12], pdf)


if __name__ == "__main__":
    unittest.main()
