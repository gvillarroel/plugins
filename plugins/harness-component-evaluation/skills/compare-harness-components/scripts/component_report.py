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
                      f'{round(arm["reliable"] * s["cases"])} of {s["cases"]}', arm["rate_bootstrap_sd"])
                     for arm in (a, b)]
        self.chart_alt = ". ".join(
            f"{label}, {count}, {_percent(rate)}" + (f" ± {_number(100 * sd)} pp" if sd is not None else "")
            for label, rate, count, sd in self.arms)
        uncertainty = s["uncertainty"]
        self.level = f'{100 * uncertainty["confidence_level"]:.10g}%'
        ci = uncertainty["delta_ci_pp"]
        overlap = uncertainty["sd_overlap_pct"]
        if ci is None:
            self.interval = f"{self.level} confidence interval and SD unavailable."
            self.caption = uncertainty["unavailable_reason"]
        else:
            bounds = " to ".join(_number(x, signed=True) for x in ci)
            self.interval = f"The {self.level} confidence interval spans {bounds} pp."
            if not overlap:
                self.caption = "The ±1 SD ranges do not overlap."
            elif _number(overlap[0]) == _number(overlap[1]):
                self.caption = f"The ±1 SD ranges meet at {_number(overlap[0])}%."
            else:
                self.caption = f"The ±1 SD ranges overlap from {_number(overlap[0])}% to {_number(overlap[1])}%."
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
            self.test = "The exact McNemar test requires independent task pairs."
        else:
            comparison = "< 0.001" if p < 0.001 else f"= {p:.3f}"
            self.test = f"Exact McNemar test, p {comparison} (threshold {alpha:g})."
        if ci is not None:
            self.test = ("Whiskers show one bootstrap standard deviation of each rate. "
                         "The paired score interval is approximate. " + self.test)
            if any(sd == 0 for _, _, _, sd in self.arms):
                self.test += " Zero SD reflects identical outcomes on these tasks alone."
            if (ci[0] <= 0 <= ci[1]) != (p > alpha):
                self.test += " The interval and exact test differ. The exact test governs the decision."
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
              f"![{_md(d.chart_alt)}](reliability.svg)", "", d.caption, "",
              f"**{d.delta}**. {d.interval}", "", d.pairs, "", "## Performance breakdown", "",
              "| " + " | ".join(map(_md, d.columns)) + " |", "| --- | ---: | ---: | ---: |"]
    lines.extend("| " + " | ".join(map(_md, row)) + " |" for row in d.rows)
    lines += ["", d.note, "", "## Evaluation details", "", _md(d.scope), "", _md(d.test)]
    if d.limits:
        lines += ["", _md(" ".join(d.limits))]
    lines += ["", f"**Next step**  {_md(d.next_step)}"]
    return "\n".join(lines) + "\n"


def _chart(d, palette):
    """Use a single vector drawing for the PDF and Markdown, on a common 0–100% scale."""
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib.colors import HexColor
    from reportlab.pdfbase.pdfmetrics import stringWidth

    def wrap_label(value):
        lines = []
        while stringWidth(value, "Helvetica-Bold", 10.5) > 110:
            end = len(value)
            while stringWidth(value[:end], "Helvetica-Bold", 10.5) > 110:
                end -= 1
            space = value.rfind(" ", 0, end + 1)
            end = space if space > 0 else end
            lines.append(value[:end])
            value = value[end:].lstrip()
        return lines + [value]

    colors = {key: HexColor(value) for key, value in palette.items()}
    rows = [(wrap_label(label), rate, count, sd)
            for label, rate, count, sd in d.arms]
    heights = [max(31, len(lines) * 13 + 8) for lines, *_ in rows]
    drawing = Drawing(512, sum(heights))
    left, span = 118, 216

    def text(x, y, value, bold=False, right=False, size=10.5):
        drawing.add(String(x, y - size * 0.34, value, fontSize=size, fillColor=colors["ink"],
                           fontName="Helvetica-Bold" if bold else "Helvetica",
                           textAnchor="end" if right else "start"))

    top = drawing.height
    for (lines, rate, count, sd), height, role in zip(rows, heights, ("ink", "primary")):
        y = top - height / 2
        top -= height
        for i, line in enumerate(lines):
            text(0, y + ((len(lines) - 1) / 2 - i) * 13, line, bold=True)
        for fraction, shade in ((1, "quiet"), (rate, role)):
            if fraction:
                drawing.add(Rect(left, y - 5, span * fraction, 10,
                                 strokeColor=None, fillColor=colors[shade]))
        if sd is not None:
            lo = left + span * max(0, rate - sd)
            hi = left + span * min(1, rate + sd)
            # A white outline keeps the same whisker visible on both parts of the bar.
            for color, weight in (("surface", 3.3), ("inkDark", 1.35)):
                for segment in ((lo, y, hi, y), (lo, y - 6, lo, y + 6), (hi, y - 6, hi, y + 6)):
                    drawing.add(Line(*segment, strokeColor=colors[color], strokeWidth=weight))
        text(400, y, count, right=True, size=10)
        text(453, y, _percent(rate), bold=True, right=True)
        text(509, y, f"±{_number(100 * sd)} pp" if sd is not None else "N/A", right=True, size=10)
    return drawing


def _svg(chart, d):
    """Serialize the same three vector primitives with exact colors and browser-safe fonts."""
    from reportlab.graphics.shapes import Line, Rect, String

    def color(value):
        return "#" + value.hexval()[2:]

    h = chart.height
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{chart.width * 1.5:g}" height="{h * 1.5:g}" '
        f'viewBox="0 0 {chart.width} {h}" font-family="Helvetica, Arial, sans-serif">',
        '<title>Tasks passed on every attempt</title>', f'<desc>{escape(d.chart_alt)}</desc>',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for item in chart.contents:
        if isinstance(item, Rect):
            lines.append(f'<rect x="{item.x:g}" y="{h-item.y-item.height:g}" width="{item.width:.6f}" '
                         f'height="{item.height:g}" fill="{color(item.fillColor)}"/>')
        elif isinstance(item, Line):
            lines.append(f'<line x1="{item.x1:.6f}" x2="{item.x2:.6f}" y1="{h-item.y1:g}" y2="{h-item.y2:g}" '
                         f'stroke="{color(item.strokeColor)}" stroke-width="{item.strokeWidth:g}"/>')
        elif isinstance(item, String):
            weight = 700 if "Bold" in item.fontName else 400
            lines.append(f'<text x="{item.x:g}" y="{h-item.y:g}" text-anchor="{item.textAnchor}" '
                         f'font-size="{item.fontSize:g}" font-weight="{weight}" fill="{color(item.fillColor)}">'
                         f'{escape(item.text)}</text>')
    return "\n".join(lines + ["</svg>", ""])


def _pdf(d, palette, chart):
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
    story.append(chart)
    gap(3)
    story.append(para(d.caption, 10))
    gap(8)
    story.append(para(d.interval, 10.5, label=d.delta + "."))
    gap(3)
    story.append(para(d.pairs, 10))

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
    chart = _chart(brief, palette)
    svg = _svg(chart, brief)
    pdf = _pdf(brief, palette, chart)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "report.md").write_text(markdown, encoding="utf-8", newline="\n")
    (output_dir / "reliability.svg").write_text(svg, encoding="utf-8", newline="\n")
    (output_dir / "report.pdf").write_bytes(pdf)
