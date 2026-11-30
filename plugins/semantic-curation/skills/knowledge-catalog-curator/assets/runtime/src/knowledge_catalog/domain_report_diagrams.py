"""Vector opening diagrams for a single domain. All groupings and states come from the caller."""

from itertools import groupby, islice
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.platypus import Flowable, Paragraph

BURGUNDY = "#9e1b32"
CHARCOAL = "#333e48"
GRAY = "#696969"
PAPER = "#f7f7f7"
LEAF = "#e7e7e7"
WHITE = "#ffffff"
BLACK = "#000000"
NODE_PADDING = 11
LEAF_GAP = 4
BRANCH_GAP = 8

# Shape, ink and text carry each state independently of color vision.
STATES = {
    "present": ("Present", "solid", CHARCOAL),
    "conditional": ("Conditional", "half", CHARCOAL),
    "absent": ("Absent", "minus", BURGUNDY),
    "unknown": ("Unknown", "open", GRAY),
    "conflict": ("Conflicting", "cross", "#6d1222"),
    "contested": ("Contested", "triangle", "#6d1222"),
    "scope-dependent": ("Scope-dependent", "diamond", "#4f4f4f"),
    "mixed": ("Mixed", "square", "#4f4f4f"),
}


def _font(bold=False):
    name = "KCReportOpenSansBold" if bold else "KCReportOpenSans"
    if name in pdfmetrics.getRegisteredFontNames():
        return name
    return "Helvetica-Bold" if bold else "Helvetica"


def _batches(values, size):
    stream = iter(values)
    while batch := list(islice(stream, size)):
        yield batch


class _Label:
    """Measure wrapped labels. Callers can cap card text or preserve a complete hierarchy title."""

    def __init__(self, value, width, *, size=9.3, bold=False, ink=BLACK, lines=12):
        self.anchor = value.get("anchor") if isinstance(value, dict) else None
        self.change = value.get("change") if isinstance(value, dict) else None
        leading = size + 2.3
        style = ParagraphStyle(
            "Node",
            fontName=_font(bold),
            fontSize=size,
            leading=leading,
            textColor=colors.HexColor(ink),
            splitLongWords=True,
        )
        if isinstance(value, tuple):
            # A single example box can link to each of its concepts independently.
            labels = [
                f'<a href={quoteattr("#" + node["anchor"])}>{escape(node["label"])}</a>' for node in value
            ]
            self.paragraph = Paragraph(" &nbsp;·&nbsp; ".join(labels), style)
            self.height = self.paragraph.wrap(max(1, width), 100000)[1]
            return
        text = " ".join(str(value["label"] if isinstance(value, dict) else value).split())
        text = "".join(char for char in text if ord(char) >= 32)

        def measure(content):
            paragraph = Paragraph(escape(content), style)
            return paragraph, paragraph.wrap(max(1, width), 100000)[1]

        self.paragraph, self.height = measure(text)
        if lines is None:
            # Catalog titles can be 512 characters. Preserve even the words that distinguish
            # two long siblings, while keeping a single box small enough for a fresh page.
            while self.height > 440 and style.fontSize > 8:
                style.fontSize = max(8, style.fontSize - 0.5)
                style.leading = style.fontSize + 2.3
                self.paragraph, self.height = measure(text)
        elif self.height > lines * leading:
            low, high = 0, len(text)
            while low < high:
                mid = (low + high + 1) // 2
                if measure(text[:mid].rstrip() + "…")[1] <= lines * leading:
                    low = mid
                else:
                    high = mid - 1
            self.paragraph, self.height = measure(text[:low].rstrip() + "…")

    def draw(self, canvas, x, top, width):
        self.paragraph.drawOn(canvas, x, top - self.height)
        if self.anchor:
            canvas.linkRect("", self.anchor, (x, top - self.height, x + width, top), relative=1, thickness=0)


class _PageDiagram(Flowable):
    """Split at a complete row; connectors, roots and keys are redrawn on the next page."""

    def __init__(self, context, rows):
        super().__init__()
        self.context = context
        self.rows = rows
        self.spaceAfter = 8

    def split(self, width, height):
        low, high = 0, len(self.rows) - 1
        while low < high:
            mid = (low + high + 1) // 2
            first = type(self)(self.context, self.rows[:mid])
            if first.wrap(width, height)[1] <= height:
                low = mid
            else:
                high = mid - 1
        if not low:
            return []
        return [type(self)(self.context, self.rows[:low]), type(self)(self.context, self.rows[low:])]


def _box(canvas, label, x, center, width, fill, padding):
    h = label.height + padding
    canvas.setFillColor(colors.HexColor(fill))
    canvas.roundRect(x, center - h / 2, width, h, 3, fill=1, stroke=0)
    label.draw(canvas, x + 6, center + label.height / 2, width - 12)


def _fork(canvas, start, midpoint, end, source_y, targets, change=None):
    if not targets:
        return
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor(BURGUNDY if change == "added" else GRAY))
    if change == "deleted":
        canvas.setDash(4, 3)
    canvas.setLineWidth(0.8)
    canvas.line(start, source_y, midpoint, source_y)
    canvas.line(midpoint, min(source_y, min(targets)), midpoint, max(source_y, max(targets)))
    for target in targets:
        canvas.line(midpoint, target, end, target)
    canvas.restoreState()


class _Structure(_PageDiagram):
    def wrap(self, width, height):
        self.width = width
        root, self.headings = self.context
        self.has_leaves = any(value is not None for _, _, value in self.rows)
        gap = min(22, width * 0.05)
        if root is None:
            self.bx = 0
            self.b = (width - gap) * 0.38
        elif self.has_leaves:
            available = width - 2 * gap
            self.a, self.b = available * 0.23, available * 0.29
            self.bx = self.a + gap
        else:
            available = width - gap
            self.a, self.b = available * 0.38, available * 0.62
            self.bx = self.a + gap
        self.cx = self.bx + self.b + gap
        self.c = width - self.cx
        self.root = _Label(root, self.a - 12, size=11.5, bold=True, ink=WHITE, lines=None) if root is not None else None
        measured = []
        for _, same in groupby(self.rows, key=lambda row: row[0]):
            members = list(same)
            branch = _Label(members[0][1], self.b - 12, size=11, bold=True, ink=WHITE, lines=None)
            leaves = []
            for _, _, value in members:
                if value is not None:
                    marked = isinstance(value, dict) and value.get("change") in {"added", "deleted"}
                    leaves.append(_Label(value, self.c - 12, size=10.5, bold=marked, ink=WHITE if marked else BLACK, lines=None))
            measured.append((branch, leaves))
        self._space(measured, NODE_PADDING, LEAF_GAP, BRANCH_GAP)
        if self.height > height:
            self._space(measured, 7, 2, 5)
            if self.height > height:
                self._space(measured, NODE_PADDING, LEAF_GAP, BRANCH_GAP)
        return width, self.height

    def _space(self, groups, padding, leaf_gap, branch_gap):
        self.padding, self.leaf_gap, self.branch_gap = padding, leaf_gap, branch_gap
        self.groups = []
        for branch, leaves in groups:
            leaf_height = sum(leaf.height + padding for leaf in leaves) + max(0, len(leaves) - 1) * leaf_gap
            self.groups.append((branch, leaves, max(branch.height + padding, leaf_height), leaf_height))
        self.content_height = max(self.root.height + padding if self.root else 0,
                                  sum(g[2] for g in self.groups) + max(0, len(self.groups) - 1) * branch_gap)
        self.height = 25 + self.content_height

    def split(self, width, height):
        pages = super().split(width, height)
        if pages:
            first, rest = pages
            last_group = first.rows[-1][0]
            if last_group == rest.rows[0][0]:
                boundary = next(i for i, row in enumerate(first.rows) if row[0] == last_group)
                if boundary:
                    return [_Structure(self.context, self.rows[:boundary]), _Structure(self.context, self.rows[boundary:])]
                fresh_height = getattr(getattr(self, "_frame", None), "_aH", height)
                if fresh_height > height:
                    siblings = next(groupby(self.rows, key=lambda row: row[0]))[1]
                    if _Structure(self.context, list(siblings)).wrap(width, fresh_height)[1] <= fresh_height:
                        return []
        return pages

    def draw(self):
        c = self.canv
        c.setFont(_font(True), 10.5)
        c.setFillColor(colors.HexColor(CHARCOAL))
        starts = (0, self.bx, self.cx) if self.has_leaves else (0, self.bx)
        if not self.root:
            starts = (self.bx, self.cx)
        for x, title in zip(starts, self.headings):
            c.drawString(x + 5, self.height - 12, title)
        top = (self.content_height + sum(g[2] for g in self.groups) + self.branch_gap * (len(self.groups) - 1)) / 2
        centers = []
        for branch, leaves, band, leaf_height in self.groups:
            center = top - band / 2
            centers.append(center)
            leaf_top = center + leaf_height / 2
            child_centers = []
            for leaf in leaves:
                y = leaf_top - (leaf.height + self.padding) / 2
                child_centers.append(y)
                fill = {"added": BURGUNDY, "deleted": GRAY}.get(leaf.change, LEAF)
                _box(c, leaf, self.cx, y, self.c, fill, self.padding)
                leaf_top -= leaf.height + self.padding + self.leaf_gap
            right = self.bx + self.b
            _fork(c, right, (right + self.cx) / 2, self.cx, center, child_centers, branch.change)
            _box(c, branch, self.bx, center, self.b, CHARCOAL, self.padding)
            top -= band + self.branch_gap
        if self.root:
            center = self.content_height / 2
            _fork(c, self.a, (self.a + self.bx) / 2, self.bx, center, centers)
            _box(c, self.root, 0, center, self.a, BURGUNDY, self.padding)


def structure_diagrams(domain_title, branches, headings=("Domain", "Category", "Concept")):
    """Yield a tree, or a two-column forest when domain_title is None. Labels may include an anchor."""

    context = domain_title, headings
    pending = []
    for index, (category, leaves) in enumerate(branches):
        children = list(leaves) or [None]
        for chunk in _batches(children, 16):
            if len(pending) + len(chunk) > 16:
                yield _Structure(context, pending)
                pending = []
            pending.extend((index, category, child) for child in chunk)
    if pending:
        yield _Structure(context, pending)


def _marker(canvas, x, y, state, scale=1):
    _, shape, color = STATES[state]
    c, r = canvas, 3.8
    c.saveState()
    c.translate(x, y)
    c.scale(scale, scale)
    x, y = 0, 0
    c.setFillColor(colors.HexColor(color))
    c.setStrokeColor(colors.HexColor(color))
    c.setLineWidth(1.2)
    if shape == "solid":
        c.circle(x, y, r, stroke=0, fill=1)
    elif shape == "minus":
        c.roundRect(x - 4.3, y - 1.6, 8.6, 3.2, 0.9, stroke=0, fill=1)
    elif shape == "cross":
        c.setLineWidth(2)
        c.line(x - 2.8, y - 2.8, x + 2.8, y + 2.8)
        c.line(x - 2.8, y + 2.8, x + 2.8, y - 2.8)
    elif shape == "diamond":
        p = c.beginPath()
        p.moveTo(x, y + 4)
        p.lineTo(x + 4, y)
        p.lineTo(x, y - 4)
        p.lineTo(x - 4, y)
        p.close()
        c.drawPath(p)
        c.line(x - 2, y - 2, x + 2, y + 2)
    elif shape == "triangle":
        p = c.beginPath()
        p.moveTo(x, y + 4.2)
        p.lineTo(x + 4.2, y - 3.5)
        p.lineTo(x - 4.2, y - 3.5)
        p.close()
        c.drawPath(p)
    elif shape == "square":
        c.rect(x - r, y - r, 2 * r, 2 * r)
        c.line(x - r, y - r, x + r, y + r)
    else:
        if shape == "half":
            c.wedge(x - r, y - r, x + r, y + r, 90, 180, stroke=0, fill=1)
        c.circle(x, y, r)
    c.restoreState()


class _Evidence(_PageDiagram):
    def wrap(self, width, height):
        self.width = width
        states, self.shared_concept = self.context
        columns = max(len(row) for row in self.rows)
        self.column_width = (width - (columns - 1) * 10) / columns
        self.legend = []
        x, y = 0, 0
        for state in states:
            text = STATES[state][0]
            span = pdfmetrics.stringWidth(text, _font(), 8.5) + 25
            if x and x + span - 10 > width:
                x = 0
                y += 15
            self.legend.append((state, x, y))
            x += span
        self.legend_height = y + 21
        self.note = None
        if "unknown" in states or "absent" in states:
            self.note = _Label(
                "Unknown means no determination is recorded. Absent means a source explicitly rules it out in the cited scope.",
                width,
                size=8.5,
                ink=CHARCOAL,
            )
            self.legend_height += self.note.height + 4
        self.cards = []
        for row in self.rows:
            cards = []
            for subject, concepts in row:
                size = 12 if self.shared_concept else 10.8
                title = _Label(subject, self.column_width - 20, size=size, bold=True, lines=7)
                if self.shared_concept:
                    items = [(None, concepts[0][1])]
                    depth = title.height + 41
                else:
                    items = [
                        (_Label(label, self.column_width - 33, size=9, lines=7), state)
                        for label, state in concepts
                    ]
                    depth = 16 + title.height + sum(label.height + 16 for label, _ in items)
                cards.append((title, items, depth))
            self.cards.append((cards, max(card[2] for card in cards)))
        self.height = self.legend_height + sum(h for _, h in self.cards) + 7 * (len(self.cards) - 1)
        return width, self.height

    def draw(self):
        c = self.canv
        c.setFont(_font(), 8.5)
        for state, x, offset in self.legend:
            baseline = self.height - offset - 9
            _marker(c, x + 4, baseline + 3, state)
            c.setFillColor(colors.HexColor(BLACK))
            c.drawString(x + 13, baseline, STATES[state][0])
        if self.note:
            self.note.draw(c, 0, self.height - self.legend_height + self.note.height + 6, self.width)
        top = self.height - self.legend_height
        for cards, height in self.cards:
            for index, (header, items, _) in enumerate(cards):
                x = index * (self.column_width + 10)
                c.setFillColor(colors.HexColor(PAPER))
                c.roundRect(x, top - height, self.column_width, height, 4, fill=1, stroke=0)
                y = top - (10 if self.shared_concept else 7)
                header.draw(c, x + 10, y, self.column_width - 20)
                if self.shared_concept:
                    state = items[0][1]
                    baseline = top - height + 11
                    _marker(c, x + 16, baseline + 4.7, state, scale=1.4)
                    c.setFillColor(colors.HexColor(STATES[state][2]))
                    c.setFont(_font(True), 13)
                    c.drawString(x + 29, baseline, STATES[state][0])
                    continue
                y -= header.height + 5
                for label, state in items:
                    _marker(c, x + 14, y - 5.8, state)
                    label.draw(c, x + 23, y, self.column_width - 33)
                    c.setFillColor(colors.HexColor(STATES[state][2]))
                    c.setFont(_font(True), 8)
                    c.drawString(x + 23, y - label.height - 8.5, STATES[state][0])
                    y -= label.height + 16
            top -= height + 7


def evidence_diagrams(subjects, *, shared_concept=False):
    """Yield evidence cards. A shared concept appears in the caller's heading, once for all subjects."""

    def cards():
        for subject, observations in subjects:
            for pair in _batches(observations, 2):
                if shared_concept and len(pair) != 1:
                    raise ValueError("A shared-concept card requires a single observation per subject.")
                normalized = []
                for label, state in pair:
                    key = "conflict" if state == "conflicting" else state
                    if key not in STATES:
                        raise ValueError(f"Unrecognized evidence state {state!r}.")
                    normalized.append((label, key))
                yield subject, normalized

    for rows in _batches(_batches(cards(), 2), 4):
        shown = {state for row in rows for _, pair in row for _, state in pair}
        yield _Evidence(([state for state in STATES if state in shown], shared_concept), rows)
