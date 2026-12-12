"""Render a decision-first English brief from reviewed aggregate data."""

from html import escape
from io import BytesIO
import json
from pathlib import Path
import re


PALETTE = Path(__file__).resolve().parents[1] / "assets/palettes/colorsets.json"
SPLITS = {"development": "Development", "validation": "Validation", "holdout": "Holdout"}


def _number(value, digits=1, *, signed=False):
    magnitude = abs(value)
    if magnitude > 1e6 or 0 < magnitude < 0.5 * 10**-digits:
        text = f"{magnitude:.3g}"
    else:
        text = f"{magnitude:,.{digits}f}"
    sign = ("+" if value > 0 else "-") if signed and value else ""
    return sign + text


def _percent(value):
    return _number(100 * value) + "%"


def _row(name, a, b, unit="", digits=1):
    def fmt(value, delta=False):
        if value is None:
            return "N/A"
        if unit == "%":
            return _number(100 * value, signed=delta) + (" pp" if delta else "%")
        return _number(value, digits, signed=delta) + unit

    return (name, fmt(a), fmt(b), fmt(None if a is None or b is None else b - a, True))


class _Brief:
    """Keep the reading order, labels, precision and denominators identical."""

    def __init__(self, s):
        a, b = s["baseline"], s["candidate"]
        self.title = f'{a["label"]} vs. {b["label"]}'
        self.synthetic = s["synthetic"]
        self.decision = s["decision"]
        self.takeaway = s["takeaway"]
        unit = "percentage point" if abs(s["delta_pp"]) == 1 else "percentage points"
        self.delta = _number(s["delta_pp"], signed=True) + " " + unit
        self.arms = [(arm["label"], arm["reliable"],
                      f'{round(arm["reliable"] * s["cases"])} of {s["cases"]}')
                     for arm in (a, b)]
        self.pairs = (f'{s["wins"]} improved, {s["losses"]} regressed, '
                      f'and {s["ties"]} stayed the same.')
        self.columns = ("Measure", a["label"], b["label"], "Change")
        self.rows = [
            _row("Tasks passed at least once", a["any_pass"], b["any_pass"], "%"),
            _row("Successful attempts", a["success"], b["success"], "%"),
            _row("Attempts with critical failures", a["critical"], b["critical"], digits=0),
            *[_row(c["label"], c["baseline"], c["candidate"], "%") for c in s["checks"]],
            _row("Mean cost per attempt (USD)", a["cost_usd"], b["cost_usd"], digits=5),
            _row("95th-percentile latency", a["p95_s"], b["p95_s"], " s"),
            _row("Mean tokens per attempt", a["tokens"], b["tokens"]),
        ]
        self.note = "pp = percentage points. Changes use unrounded values."
        if any("N/A" in row for row in self.rows):
            self.note += " N/A means data were unavailable."

        family = "family" if s["families"] == 1 else "families"
        attempt = "attempt" if s["repeats"] == 1 else "attempts"
        task = "task" if s["cases"] == 1 else "tasks"
        self.scope = (f'{SPLITS[s["split"]]} set of {s["cases"]} {task} across {s["families"]} {family}, '
                      f'with {s["repeats"]} {attempt} per task per configuration.')
        if s["kind"] != "model":
            self.scope += f' Both used {s["model"]}.'
        p = s["p_value"]
        alpha = s["gates"]["alpha"]
        if p is None:
            self.test = "Several tasks share a family, so the exact McNemar test was omitted."
        else:
            comparison = "< 0.001" if p < 0.001 else f"= {p:.3f}"
            self.test = f"Exact McNemar test, p {comparison} (threshold {alpha:g})."
        self.limits = s["limits"]
        self.next_step = s["next_step"]


def _md(value):
    # Escape untrusted labels while preserving literal text and table cells.
    return re.sub(r"([\\|`*_~\[\]<>])", r"\\\1", escape(" ".join(value.split()), quote=False))


def _markdown(d, palette):
    def color(text, role):
        return f'<span style="color:{palette[role]}">{_md(text)}</span>'

    lines = [f"# {_md(d.title)}", ""]
    if d.synthetic:
        lines += ["*Synthetic example*", ""]
    lines += [f"**{color(d.decision, 'primary')}**", "", _md(d.takeaway), "",
              "## Tasks passed on every attempt", "",
              "| Configuration | Tasks | Success rate |", "| --- | ---: | ---: |"]
    for label, rate, count in d.arms:
        lines.append(f"| {_md(label)} | {count} | {_percent(rate)} |")
    lines += ["", f"**{d.delta}**. {d.pairs}", "", "## Performance breakdown", "",
              "| " + " | ".join(map(_md, d.columns)) + " |", "| --- | ---: | ---: | ---: |"]
    lines.extend("| " + " | ".join(map(_md, row)) + " |" for row in d.rows)
    lines += ["", d.note, "", "## Evaluation details", "", _md(d.scope), "", _md(d.test)]
    if d.limits:
        lines += ["", _md(" ".join(d.limits))]
    lines += ["", f"**Next step**  {_md(d.next_step)}"]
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
    page = Canvas(stream, pagesize=A4, invariant=1, lang="en-US")
    page.setTitle(d.title)
    page.setAuthor("Harness Component Evaluation")
    w, h = A4
    margin = 42
    width = w - 2 * margin

    def para(text, size=11, bold=False, color="ink", right=False, label=""):
        style = ParagraphStyle("text", fontName="Helvetica-Bold" if bold else "Helvetica",
                               textColor=colors[color], fontSize=size, leading=size * 1.3,
                               alignment=2 if right else 0)
        prefix = f"<b>{escape(label)}</b>&nbsp;&nbsp;" if label else ""
        return Paragraph(prefix + escape(text), style)

    def table(data, widths, rules=(), pad=5):
        style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("LEFTPADDING", (0, 0), (-1, -1), 0),
                 ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                 ("TOPPADDING", (0, 0), (-1, -1), pad),
                 ("BOTTOMPADDING", (0, 0), (-1, -1), pad)]
        return Table(data, colWidths=widths, style=style + list(rules))

    story = []

    def gap(space):
        story.append(Spacer(1, space))

    def section(title):
        gap(25)
        story.append(para(title, 14, True, "inkDark"))
        gap(7)

    if d.synthetic:
        story.append(para("Synthetic example", 10))
        gap(5)
    story.append(para(d.title, 26, True, "inkDark"))
    gap(12)
    story.append(para(d.decision, 17, True, "primary"))
    gap(4)
    story.append(para(d.takeaway, 11.5))

    section("Tasks passed on every attempt")
    bars = []
    for (label, rate, count), role in zip(d.arms, ("ink", "primary")):
        bar = Drawing(220, 9)
        for length, shade in ((220, "quiet"), (220 * rate, role)):
            if length:
                bar.add(Rect(0, 0, length, 9, strokeColor=None, fillColor=colors[shade]))
        bars.append([para(label, 11, True), bar, para(count, 10.5, right=True),
                     para(_percent(rate), 11, True, right=True)])
    story.append(table(bars, [width - 368, 225, 78, 65], [
        ("RIGHTPADDING", (0, 0), (0, -1), 10),
    ], pad=6))
    gap(5)
    story.append(para(d.pairs, 10.5, label=d.delta + "."))

    section("Performance breakdown")
    data = [[para(cell, 10, True, right=i > 0) for i, cell in enumerate(d.columns)]]
    data.extend([para(cell, 10.5, right=i > 0) for i, cell in enumerate(row)] for row in d.rows)
    story.append(table(data, [width - 289, 96, 99, 94], [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors["ink"]),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors["quiet"]),
        ("LEFTPADDING", (1, 0), (-1, -1), 8),
    ], pad=5.5))
    gap(7)
    story.append(para(d.note, 9))

    section("Evaluation details")
    story.append(para(d.scope, 10))
    gap(4)
    story.append(para(d.test, 10))
    if d.limits:
        gap(4)
        story.append(para(" ".join(d.limits), 10))
    gap(12)
    story.append(para(d.next_step, 10.5, label="Next step"))

    # Long labels wrap without truncating the result or adding a blank page.
    block = KeepInFrame(width, h - 2 * margin, story, mode="shrink")
    _, used = block.wrapOn(page, width, h - 2 * margin)
    block.drawOn(page, margin, h - margin - used)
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
