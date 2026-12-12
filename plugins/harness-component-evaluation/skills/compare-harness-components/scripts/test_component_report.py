"""Presentation checks with synthetic aggregates and no network access."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfReader

from component_report import write_reports


def example():
    return {
        "study": "plugin-de-busqueda", "kind": "plugin", "synthetic": True,
        "split": "validation", "model": "modelo de prueba", "digest": "1234abcd" * 8,
        "cases": 20, "families": 20, "repeats": 3,
        "hypothesis": "El plugin permite recuperar la evidencia correcta en más casos sin aumentar el costo.",
        "baseline": {"label": "Sin plugin", "reliable": 0.55, "any_pass": 0.85, "success": 0.7,
                     "cost_usd": 0.021, "p95_s": 8.3, "tokens": 1400, "critical": 0},
        "candidate": {"label": "Con plugin", "reliable": 0.7, "any_pass": 0.9, "success": 0.8,
                      "cost_usd": 0.026, "p95_s": 9.7, "tokens": 2100, "critical": 1},
        "delta_pp": 15, "wins": 4, "losses": 1, "ties": 15, "p_value": 0.375,
        "checks": [{"label": "Recuperación de evidencia", "baseline": 0.8, "candidate": 0.95},
                   {"label": "Citas verificables", "baseline": 0.9, "candidate": 0.85}],
        "decision": "Conservar la versión base",
        "reasons": ["La variante introduce un fallo crítico.", "El costo por intento supera el límite acordado."],
        "next_step": "Revisar el fallo en desarrollo y validar el cambio con casos independientes.",
        "trace": "PRIVATE_PROMPT",
    }


class ComponentReportTests(unittest.TestCase):
    def render(self, summary):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "preview"
            write_reports(summary, folder)
            markdown = (folder / "report.md").read_text(encoding="utf-8")
            pdf = PdfReader(folder / "report.pdf")
            self.assertEqual(len(pdf.pages), 1)
            return markdown, pdf.pages[0].extract_text()

    def test_both_formats_use_the_same_aggregates(self):
        md, pdf = self.render(example())
        for text in (md, pdf):
            for expected in ("DATOS SINTÉTICOS", "Conservar la versión base", "Sin plugin", "Con plugin",
                             "+15,0 pp", "0,0260 USD", "0,375", "-5,0 pp", "1234abcd1234"):
                self.assertIn(expected, text)
            self.assertNotIn("PRIVATE_PROMPT", text)
        self.assertIn("#9e1b32", md)
        self.assertIn("#333e48", md)

    def test_escaping_and_missing_usage(self):
        data = example()
        data.update(synthetic=False, p_value=None, families=10, checks=[])
        data["baseline"].update(label="A | <img> [b](url)", tokens=None)
        md, pdf = self.render(data)
        self.assertIn(r"A \| &lt;img&gt; \[b\](url)", md)
        self.assertIn("A | <img> [b](url)", pdf)
        for text in (md, pdf):
            self.assertIn("casos relacionados", text)
            self.assertIn("s/d", text)
            self.assertNotIn("DATOS SINTÉTICOS", text)
            self.assertNotIn("Éxito por criterio", text)

    def test_full_length_with_four_criteria(self):
        data = example()
        data.update(study="x" * 48, model="m" * 48, reasons=["R" * 110] * 3,
                    next_step="N" * 146 + " fin", hypothesis="H" * 150, p_value=0.0009,
                    checks=[{"label": "C" * 40, "baseline": 0.9, "candidate": 0.98}] * 4)
        data["baseline"]["label"] = "A" * 32
        data["candidate"]["label"] = "B" * 32
        _, pdf = self.render(data)
        self.assertIn("p < 0,001", pdf)
        self.assertIn("fin", pdf)
        self.assertIn("1234abcd1234", pdf)


if __name__ == "__main__":
    unittest.main()
