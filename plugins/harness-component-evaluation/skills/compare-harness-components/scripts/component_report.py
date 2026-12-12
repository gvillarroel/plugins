"""Render the same neutral, aggregate comparison in English Markdown and PDF."""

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


def _latency(a, b):
    """Use a common scale for the two arms and the difference."""
    peak = max(a or 0, b or 0)
    multiplier, unit = 1, " s"
    if 0 < peak < 0.001:
        multiplier, unit = 1_000_000, " µs"
    elif 0 < peak < 1:
        multiplier, unit = 1_000, " ms"
    return _row("95th-percentile latency", None if a is None else a * multiplier,
                None if b is None else b * multiplier, unit)


def _p_comparison(p, alpha):
    """Keep a rounded p-value on the same side of the declared threshold."""
    if p < 0.001 and alpha >= 0.001:
        return "< 0.001"
    if p == 0:
        # The exact binomial tail is positive even when it underflows a float.
        return f"< {alpha}"
    for digits in range(3, 10):
        value = f"{p:.{digits}f}"
        rounded = float(value)
        if (rounded == p or (0 < rounded < alpha and p < alpha)
                or (alpha < rounded < 1 and p > alpha)):
            return "= " + value
    return f"= {p}"


def _counts(row):
    return tuple(str(row[key]) for key in ("both", "baseline_only", "candidate_only", "neither"))


class RateBrief:
    """Shared chart and uncertainty for two rates on the same set of tasks."""

    def __init__(self, s):
        a, b = s["baseline"], s["candidate"]
        self.title = f'{a["label"]} vs. {b["label"]}'
        self.chart_heading = "Tasks passed on every attempt"
        self.synthetic = s["synthetic"]
        self.direction = f'{b["label"]} minus {a["label"]}'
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
            self.interval = f"{self.level} confidence interval from {bounds} pp."
            if not overlap:
                self.caption = "The ±1 SD ranges do not overlap."
            elif overlap[0] == overlap[1]:
                self.caption = f"The ±1 SD ranges meet at {_number(overlap[0])}%."
            else:
                # Do not turn a narrow intersection into a single point by rounding.
                for digits in range(1, 9):
                    low, high = (_number(value, digits) for value in overlap)
                    if low != high:
                        break
                else:
                    low, high = map(str, overlap)
                self.caption = f"The ±1 SD ranges overlap from {low}% to {high}%."


class _Brief(RateBrief):
    """Use only approved aggregate fields in the comparison tables."""

    def __init__(self, s):
        super().__init__(s)
        a, b = s["baseline"], s["candidate"]
        ci = s["uncertainty"]["delta_ci_pp"]
        details = s["breakdown"]
        total = details["overall"]
        exclusive = (a["label"] + " only", b["label"] + " only")
        self.task_columns = ("Task group", "Tasks", "Both passed", *exclusive, "Neither passed")
        # Suppress the whole partition so subtraction cannot recover a lone task.
        development = s["split"] == "development"
        groups = details["categories"] or details["suites"]
        if not development or any(group["total"] < 2 for group in groups):
            groups = []
        self.tasks = [(r["label"], str(r["total"]), *_counts(r)) for r in [total, *groups]]
        self.fail_columns = ("Outcome or check", "Both failed", *exclusive, "Neither failed")
        self.fail_title = f'Failures across {details["failed_attempts"]["total"]:,} paired attempts'
        if details["failed_attempts"]["total"] == 1:
            self.fail_title = "Failures on one paired attempt"
        self.failures = [("Task completion", *_counts(details["failed_attempts"]))]
        # Check rows count passes. Swap both and neither, then swap the two exclusive cells.
        for check in details["checks"]:
            self.failures.append((check["label"], *reversed(_counts(check))))
        self.failures.append(("Critical failure", *_counts(details["critical_attempts"])))
        self.columns = ("Measure", a["label"], b["label"], "Difference")
        self.rows = [
            _row("Tasks with mixed results", total["baseline"]["partial"], total["candidate"]["partial"], digits=0),
            _row("Tasks never passed", total["baseline"]["zero"], total["candidate"]["zero"], digits=0),
            _row("Successful attempts", a["success"], b["success"], "%"),
            _row("Mean cost per attempt (USD)", a["cost_usd"], b["cost_usd"], digits=5),
            _latency(a["p95_s"], b["p95_s"]),
            _row("Mean tokens per attempt", a["tokens"], b["tokens"]),
        ]
        if s["repeats"] == 1:
            self.rows = self.rows[3:]
        attempts = details["failed_attempts"]["total"]
        missing, partial = [], []
        for field, name, row in zip(("cost_usd", "latency_s", "tokens"),
                                    ("cost", "latency", "tokens"), self.rows[-3:]):
            if "N/A" not in row[1:3]:
                continue
            counts = [arm.get("usage_counts", {}).get(field) for arm in (a, b)]
            if counts == [0, 0]:
                missing.append(name)
            elif None not in counts and min(counts) < attempts:
                partial.append(f"{name} {counts[0]}/{attempts} and {counts[1]}/{attempts}")
        self.rows = [row for row in self.rows if row[1] != "N/A" or row[2] != "N/A"]
        self.note = "pp = percentage points. Differences use unrounded values."
        if missing:
            names = " and ".join([", ".join(missing[:-1]), missing[-1]]) if len(missing) > 1 else missing[0]
            self.note += f" Neither configuration recorded {names}."
        if partial:
            self.note += " Recorded attempts in chart order for " + ", ".join(partial) + "."
            self.note += " Estimates require complete coverage."
        if any("N/A" in row for row in self.rows):
            self.note += " N/A means data were unavailable."
        self.suite = ""
        if (groups and details["categories"] and details.get("show_regression_note") is True
                and all(r["total"] >= 2 for r in details["suites"])):
            regression = next((r for r in details["suites"] if r["label"] == "Regression"), None)
            if regression:
                na = regression["both"] + regression["baseline_only"]
                nb = regression["both"] + regression["candidate_only"]
                self.suite = (f'On the regression suite, {a["label"]} passed {na} of {regression["total"]} '
                              f'tasks on every attempt and {b["label"]} passed {nb} of {regression["total"]}.')

        family = "family" if s["families"] == 1 else "families"
        attempt = "attempt" if s["repeats"] == 1 else "attempts"
        task = "task" if s["cases"] == 1 else "tasks"
        self.scope = (f'{SPLITS[s["split"]]} set of {s["cases"]} {task} across {s["families"]} {family}, '
                      f'with {s["repeats"]} {attempt} per task per configuration.')
        if s["kind"] != "model":
            self.scope += " No model was used." if s["model"] == "none" else f' Both used {s["model"]}.'
        p = s["p_value"]
        alpha = s["gates"]["alpha"]
        if p is None:
            self.test = "The exact McNemar test requires independent task pairs."
        else:
            comparison = _p_comparison(p, alpha)
            self.test = f"Exact McNemar test, p {comparison} (threshold {alpha})."
        if ci is not None:
            self.test = ("Whiskers show one bootstrap standard deviation of each rate. "
                         "The paired score interval is approximate. " + self.test)
            if any(sd == 0 for _, _, _, sd in self.arms):
                self.test += " Zero SD reflects identical outcomes on these tasks alone."
            if (ci[0] <= 0 <= ci[1]) != (p > alpha):
                self.test += " The interval and the exact test differ at this confidence level."
        separate_groups = len(groups) > 4
        self.tables = [
            ("Task outcomes", self.task_columns, self.tasks[:1] if separate_groups else self.tasks),
            (self.fail_title, self.fail_columns, self.failures),
        ]
        if separate_groups:
            self.tables.append(("Outcomes by task group", self.task_columns, self.tasks[1:]))
        if self.rows:
            title = "Consistency and resource use" if s["repeats"] > 1 else "Resource use"
            self.tables.append((title, self.columns, self.rows))
        self.details = [item for item in (self.scope, self.suite, self.test, self.note) if item]


def _md(value):
    # Escape untrusted labels while preserving literal text and table cells.
    return re.sub(r"([\\|`*_~\[\]<>])", r"\\\1", escape(" ".join(value.split()), quote=False))


def _markdown(d, palette):
    lines = [f"# {_md(d.title)}", ""]
    if d.synthetic:
        lines += ["*Synthetic example*", ""]
    lines += [f"## {_md(d.chart_heading)}", "", f"![{_md(d.chart_alt)}](reliability.svg)", "",
              f'**<span style="color:{palette["primary"]}">{d.delta}</span>** '
              f"({_md(d.direction)}). {d.interval}", "", d.caption, ""]
    for title, columns, rows in d.tables:
        lines += [f"## {title}", "", "| " + " | ".join(map(_md, columns)) + " |",
                  "| --- |" + " ---: |" * (len(columns) - 1)]
        lines.extend("| " + " | ".join(map(_md, row)) + " |" for row in rows)
        lines.append("")
    lines += ["## Evaluation details", "", "\n\n".join(map(_md, d.details))]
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
        f'<title>{escape(d.chart_heading)}</title>', f'<desc>{escape(d.chart_alt)}</desc>',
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
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Table

    colors = {key: HexColor(value) for key, value in palette.items()}
    stream = BytesIO()
    margin = 40
    doc = BaseDocTemplate(stream, pagesize=A4, invariant=1, lang="en-US", title=d.title,
                          author="Harness Component Evaluation", leftMargin=margin, rightMargin=margin,
                          topMargin=margin, bottomMargin=margin)
    frame = Frame(margin, margin, doc.width, doc.height, 0, 0, 0, 0)
    doc.addPageTemplates(PageTemplate(id="comparison", frames=[frame]))

    def para(value, size=10, bold=False, color="ink", right=False, before=0, keep=False):
        style = ParagraphStyle("text", fontName="Helvetica-Bold" if bold else "Helvetica",
                               textColor=colors[color], fontSize=size, leading=size * 1.25,
                               spaceBefore=before, keepWithNext=keep, alignment=2 if right else 0)
        return Paragraph(escape(value), style)

    def section(title):
        return para(title, 13, True, "inkDark", before=17, keep=True)

    def table(columns, rows):
        numeric = {6: [39, 71, 87, 87, 80], 5: [71, 87, 87, 80], 4: [96, 99, 94]}[len(columns)]
        # Borrow spare label space for wide arm names before wrapping the header.
        for index, label in enumerate(columns[1:]):
            extra = min(24, max(0, doc.width - sum(numeric) - 126))
            wanted = stringWidth(label, "Helvetica-Bold", 9.5) + 8
            numeric[index] = min(numeric[index] + extra, max(numeric[index], wanted))
        data = [[para(cell, 9.5, True, right=i > 0) for i, cell in enumerate(columns)]]
        for j, row in enumerate(rows):
            bold = j == 0 and row[0] == "All tasks"
            data.append([para(cell, 10, bold, right=i > 0) for i, cell in enumerate(row)])
        return Table(data, colWidths=[doc.width - sum(numeric), *numeric], repeatRows=1, style=[
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (0, -1), 0),
            ("LEFTPADDING", (1, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 4.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4.2),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, colors["ink"]),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors["quiet"]),
        ])

    story = []
    if d.synthetic:
        story.append(para("Synthetic example"))
    delta_style = ParagraphStyle("delta", fontName="Helvetica", fontSize=10.5, leading=13.5,
                                 spaceBefore=4, textColor=colors["ink"])
    headline = f"{d.delta} ({d.direction}).  {d.interval}"
    joiner = "<br/>" if stringWidth(headline, "Helvetica", 10.5) + 12 > doc.width else " &nbsp;"
    delta = Paragraph(f'<b><font color="{palette["primary"]}">{d.delta}</font></b> '
                      f'({escape(d.direction)}).{joiner}{escape(d.interval)}', delta_style)
    story.extend([para(d.title, 24, True, "inkDark", before=4), section(d.chart_heading),
                  chart, delta, para(d.caption, 9.5, before=4)])
    for title, columns, rows in d.tables:
        story.extend([section(title), table(columns, rows)])
    story.append(KeepTogether([section("Evaluation details"),
                               *(para(note, 9.3, before=4) for note in d.details)]))
    doc.build(story)
    return stream.getvalue()


def write_reports(summary: dict, output_dir: Path) -> None:
    """Build a public comparison from the private aggregate."""
    write_brief(_Brief(summary), output_dir)


def write_brief(brief, output_dir: Path) -> None:
    """Render approved fields in all formats before writing any output."""
    palette = json.loads(PALETTE.read_text(encoding="utf-8"))["colorsets"]["colorset1"]["roles"]
    markdown = _markdown(brief, palette)
    chart = _chart(brief, palette)
    svg = _svg(chart, brief)
    pdf = _pdf(brief, palette, chart)
    output_dir.mkdir(parents=True, exist_ok=True)
    files = {"report.md": markdown.encode("utf-8"), "reliability.svg": svg.encode("utf-8"), "report.pdf": pdf}
    for name in files:
        path = output_dir / name
        if path.exists() or path.is_symlink():
            raise FileExistsError("Choose a fresh report directory")
    for name, content in files.items():
        with (output_dir / name).open("xb") as stream:
            stream.write(content)
