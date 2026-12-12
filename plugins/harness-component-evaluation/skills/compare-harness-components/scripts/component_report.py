"""Produce a Spanish decision brief from reviewed aggregate fields only."""

from html import escape
from io import BytesIO
import json
from pathlib import Path
import re


PALETTE = Path(__file__).resolve().parents[1] / "assets/palettes/colorsets.json"
SPLITS = {"development": "Desarrollo", "validation": "Validación", "holdout": "Prueba final"}


def _number(value, digits=1, *, signed=False):
    if abs(value) > 1e6 or 0 < abs(value) < 0.5 * 10**-digits:
        text = f"{abs(value):.3g}"
    else:
        text = f"{abs(value):,.{digits}f}"
    prefix = ("+" if value > 0 else "-") if signed and value else ""
    return prefix + text.translate(str.maketrans(",.", " ,"))


def _row(name, a, b, unit="", digits=1):
    def fmt(value, delta=False):
        if value is None:
            return "s/d"
        if unit == "%":
            return _number(100 * value, signed=delta) + (" pp" if delta else " %")
        return _number(value, digits, signed=delta) + (" " + unit if unit else "")

    return (name, fmt(a), fmt(b), fmt(None if a is None or b is None else b - a, True))


class _Brief:
    """Format once so the two formats use identical labels and denominators."""

    def __init__(self, s):
        def count(n, noun):
            return f"{n} {noun}" + ("" if n == 1 else "s")

        a, b = s["baseline"], s["candidate"]
        self.title = f'{a["label"]} vs. {b["label"]}'
        self.kind = f'Evaluación de componentes   /   {s["kind"]}'
        self.synthetic = s["synthetic"]
        self.study = f'Estudio {s["study"]}   /   SHA-256 del protocolo {s["digest"][:12]}'
        self.scope = "   ·   ".join([SPLITS[s["split"]], count(s["cases"], "caso"),
                                     count(s["families"], "familia"), count(s["repeats"], "intento")
                                     + " por caso", "Modelo " + s["model"]])
        self.hypothesis = s["hypothesis"]
        self.decision = s["decision"]
        self.reasons = s["reasons"]
        self.next_step = s["next_step"]
        self.delta = _number(s["delta_pp"], signed=True) + " pp"
        self.arms = [(letter + " · " + arm["label"], arm["reliable"])
                     for letter, arm in (("A", a), ("B", b))]
        self.pairs = (f'B mejora en {count(s["wins"], "caso")}, empeora en {s["losses"]} '
                      f'y empata en {s["ties"]}.')
        p = s["p_value"]
        self.test = ("Hay casos relacionados. Se omite la prueba de McNemar." if p is None else
                     "McNemar exacto, p " + ("< 0,001" if p < 0.001 else "= " + _number(p, 3)))
        self.rows = [
            _row("Éxito en al menos un intento", a["any_pass"], b["any_pass"], "%"),
            _row("Intentos exitosos", a["success"], b["success"], "%"),
            _row("Intentos con fallo crítico", a["critical"], b["critical"], digits=0),
            _row("Costo medio por intento", a["cost_usd"], b["cost_usd"], "USD", 4),
            _row("Latencia p95", a["p95_s"], b["p95_s"], "s"),
            _row("Tokens medios por intento", a["tokens"], b["tokens"]),
        ]
        self.checks = [_row(c["label"], c["baseline"], c["candidate"], "%") for c in s["checks"]]
        self.note = "pp = puntos porcentuales. Los cambios se calculan antes de redondear."
        if any("s/d" in row for row in self.rows):
            self.note += "   s/d = sin datos."


def _md(value):
    # Keep user labels in one table cell and neutralize raw HTML and links.
    return re.sub(r"([\\|`*_~\[\]<>])", r"\\\1", escape(" ".join(value.split()), quote=False))


def _markdown(d, palette):
    def color(text, role):
        return f'<span style="color:{palette[role]}">{_md(text)}</span>'

    lines = [f"# {_md(d.title)}", "", color(d.kind, "primary"), ""]
    if d.synthetic:
        lines += ["**DATOS SINTÉTICOS**", ""]
    lines += [_md(d.scope), "", f"**Hipótesis**  {_md(d.hypothesis)}", "",
              "## Recomendación orientativa", "", f"**{_md(d.decision)}**", ""]
    lines += [f"- {_md(reason)}" for reason in d.reasons]
    lines += ["", "## Éxito en todos los intentos", "",
              "| Variante | Casos con éxito sostenido |", "| --- | ---: |"]
    for (label, rate), role in zip(d.arms, ("ink", "primary")):
        lines.append(f"| {color(label, role)} | {_number(rate * 100)} % |")
    lines += ["", f"**Cambio de B respecto de A**  {d.delta}", "", d.pairs, "", _md(d.test)]
    for title, rows in (("Resultados y recursos", d.rows), ("Éxito por criterio e intento", d.checks)):
        if rows:
            lines += ["", f"## {title}", "", "| Indicador | A · Base | B · Variante | B - A |",
                      "| --- | ---: | ---: | ---: |"]
            lines.extend("| " + " | ".join(map(_md, row)) + " |" for row in rows)
    lines += ["", d.note, "", "## Siguiente paso", "", _md(d.next_step), "", "---", "", _md(d.study)]
    return "\n".join(lines) + "\n"


def _pdf(d, palette):
    from reportlab.graphics.shapes import Drawing, Rect
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import KeepInFrame, Paragraph, Spacer, Table

    colors = {key: HexColor(value) for key, value in palette.items()}
    stream = BytesIO()
    page = Canvas(stream, pagesize=A4, invariant=1)
    page.setTitle(d.title)
    w, h = A4
    margin = 38
    width = w - 2 * margin

    def para(text, size=10.5, bold=False, color="ink", right=False, label=""):
        style = ParagraphStyle("text", fontName="Helvetica-Bold" if bold else "Helvetica",
                               textColor=colors[color], fontSize=size, leading=size * 1.26,
                               alignment=2 if right else 0)
        prefix = f"<b>{escape(label)}</b>&nbsp;&nbsp;" if label else ""
        return Paragraph(prefix + escape(text), style)

    def table(data, widths, rules=(), pad=4):
        style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
        for side in ("LEFT", "RIGHT", "TOP", "BOTTOM"):
            style.append((side + "PADDING", (0, 0), (-1, -1), pad))
        return Table(data, colWidths=widths, style=style + list(rules))

    story = []

    def section(title):
        story.extend([Spacer(1, 16), para(title, 13, True, "inkDark"), Spacer(1, 6)])

    page.setFillColor(colors["primary"])
    page.rect(margin, h - 36, 23, 4, fill=1, stroke=0)
    page.setFont("Helvetica-Bold", 9)
    page.drawString(margin + 31, h - 37, d.kind.upper())
    if d.synthetic:
        page.rect(w - margin - 121, h - 43, 121, 19, fill=1, stroke=0)
        page.setFillColor(colors["surface"])
        page.drawCentredString(w - margin - 60.5, h - 37, "DATOS SINTÉTICOS")
    story += [para(d.title, 24, True, "inkDark"), Spacer(1, 6), para(d.scope, 10),
              Spacer(1, 10), para(d.hypothesis, label="Hipótesis"), Spacer(1, 16)]

    decision = [[para("RECOMENDACIÓN ORIENTATIVA", 8.5, True, "primary"),
                 para("ÉXITO SOSTENIDO   /   B - A", 8.5, True, "primary", True)],
                [para(d.decision, 16, True, "primaryDark"), para(d.delta, 16, True, "primaryDark", True)]]
    story += [table(decision, [width - 140, 140], [
        ("BACKGROUND", (0, 0), (-1, -1), colors["background"]),
        ("LINEBEFORE", (0, 0), (0, -1), 3, colors["primary"]),
        ("LEFTPADDING", (0, 0), (0, -1), 11), ("RIGHTPADDING", (-1, 0), (-1, -1), 11),
        ("TOPPADDING", (0, 0), (-1, 0), 9), ("BOTTOMPADDING", (0, -1), (-1, -1), 9),
    ], 2), Spacer(1, 5)]
    for reason in d.reasons:
        story.append(table([[para("•", 11, True, "primary"), para(reason)]], [12, width - 12], pad=1))

    section("Éxito en todos los intentos")
    bars = []
    for (label, rate), role in zip(d.arms, ("ink", "primary")):
        bar = Drawing(255, 10)
        for length, shade in ((255, "quiet"), (255 * rate, role)):
            bar.add(Rect(0, 0, length, 10, strokeColor=None, fillColor=colors[shade]))
        bars.append([para(label, 10, True, role), bar, para(_number(rate * 100) + " %", 11, True, role, True)])
    story += [table(bars, [width - 328, 264, 64]), Spacer(1, 4), para(d.pairs, 10, True),
              Spacer(1, 2), para(d.test, 9.5)]

    for label, rows in (("Resultados y recursos", d.rows), ("Éxito por criterio e intento", d.checks)):
        if not rows:
            continue
        section(label)
        data = [[para(name, 9, True, "surface", i > 0)
                 for i, name in enumerate(("Indicador", "A · Base", "B · Variante", "B - A"))]]
        data.extend([para(cell, 10, i == 3, "ink", i > 0) for i, cell in enumerate(row)] for row in rows)
        story.append(table(data, [width - 285, 93, 93, 99], [
            ("BACKGROUND", (0, 0), (-1, 0), colors["ink"]),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors["surface"], colors["background"]]),
            ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors["line"]),
        ], pad=5))
    story += [Spacer(1, 7), para(d.note, 9)]
    section("Siguiente paso")
    story.append(para(d.next_step, 10.5))

    # Keep long labels or four criteria on a single page without truncation.
    block = KeepInFrame(width, h - 112, story, mode="shrink")
    _, used = block.wrapOn(page, width, h - 112)
    block.drawOn(page, margin, h - 55 - used)
    page.setStrokeColor(colors["line"])
    page.line(margin, 44, w - margin, 44)
    page.setFillColor(colors["ink"])
    page.setFont("Helvetica", 8.5)
    page.drawString(margin, 29, d.study)
    page.drawRightString(w - margin, 29, "1 / 1")
    page.save()
    return stream.getvalue()


def write_reports(summary: dict, output_dir: Path) -> None:
    """Prepare both formats before writing either to the output directory."""
    palette = json.loads(PALETTE.read_text(encoding="utf-8"))["colorsets"]["colorset1"]["roles"]
    brief = _Brief(summary)
    markdown = _markdown(brief, palette)
    pdf = _pdf(brief, palette)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "report.md").write_text(markdown, encoding="utf-8", newline="\n")
    (output_dir / "report.pdf").write_bytes(pdf)
