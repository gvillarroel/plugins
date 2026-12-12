"""Check English briefs, their reading order and the boundary with private evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfReader

import compare_components as cmp
from component_report import write_reports


def example():
    plan = cmp.read_json((cmp.EXAMPLES / "plugin.json").read_bytes())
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
                     "+50.0 percentage points", "Performance breakdown", "Correct tool and arguments",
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
        data = example()
        data.update(synthetic=False, p_value=None, families=10, checks=[])
        data["baseline"].update(label="A | <img> [b](url)", tokens=None)
        md, pdf = self.render(data)
        self.assertIn(r"A \| &lt;img&gt; \[b\](url)", md)
        self.assertIn("A | <img> [b](url)", pdf)
        for text in (md, pdf):
            self.assertIn("Several tasks share a family", text)
            self.assertIn("N/A", text)
            self.assertNotIn("Synthetic example", text)
            self.assertNotIn("Correct tool and arguments", text)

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
