"""Measured vector layouts for a bounded set of directed RDF triples."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

INK = "#333e48"
WINE = "#9e1b32"
LINE = "#4f4f4f"
PAPER = "#ffffff"
NODE = "#e7e7e7"
FONT = "KCReportOpenSans"
BOLD = "KCReportOpenSansBold"


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    def contains(self, point, pad=0):
        x, y = point
        return abs(x - self.x) < self.w / 2 + pad and abs(y - self.y) < self.h / 2 + pad

    def overlaps(self, other, pad=0):
        return (
            abs(self.x - other.x) < (self.w + other.w) / 2 + pad
            and abs(self.y - other.y) < (self.h + other.h) / 2 + pad
        )

    def port(self, toward, gap):
        dx, dy = toward[0] - self.x, toward[1] - self.y
        ratio = max(abs(dx) / self.w, abs(dy) / self.h, 1e-9) * 2
        length = max(1, math.hypot(dx, dy))
        return self.x + dx / ratio + gap * dx / length, self.y + dy / ratio + gap * dy / length


def _lines(text, font, size, width, limit=None):
    words = " ".join(text.split()).split()
    result = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and stringWidth(candidate, font, size) > width:
            result.append(current)
            current = ""
        # Split unusually long identifiers by measured glyph widths.
        if stringWidth(word, font, size) > width:
            if current:
                result.append(current)
                current = ""
            for char in word:
                if current and stringWidth(current + char, font, size) > width:
                    result.append(current)
                    current = ""
                current += char
        else:
            current = f"{current} {word}".strip()
    if current:
        result.append(current)
    if limit and len(result) > limit:
        result = result[:limit]
        while result[-1] and stringWidth(result[-1] + "…", font, size) > width:
            result[-1] = result[-1][:-1]
        result[-1] = result[-1].rstrip() + "…"
    return result or [""]


def _length(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _unit(a, b):
    length = max(0.001, _length(a, b))
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _intersects(seg, other):
    a, b = seg
    c, d = other
    return _cross(a, b, c) * _cross(a, b, d) < 0 and _cross(c, d, a) * _cross(c, d, b) < 0


def _grid(ids, width, height):
    columns = min(3, len(ids))
    rows = math.ceil(len(ids) / columns)
    return {
        key: ((i % columns + 0.5) * width / columns, height - (i // columns + 0.5) * height / rows)
        for i, key in enumerate(ids)
    }


def _positions(ids, focus, edges, width, height, label_width):
    if len(ids) == 1:
        return {ids[0]: (width / 2, height / 2)}
    if not edges:
        return _grid(ids, width, height)
    if len(ids) == 2:
        return {ids[0]: (width * 0.19, height / 2), ids[1]: (width * 0.81, height / 2)}
    links = list(
        dict.fromkeys(tuple(sorted((e["from_id"], e["to_id"]))) for e in edges if e["from_id"] != e["to_id"])
    )
    degree = Counter(k for pair in links for k in pair)
    center = focus if focus in ids and degree[focus] else max(ids, key=lambda k: degree[k])
    ring = [k for k in ids if k != center]
    count = len(ring)
    # Top and bottom points keep labels away from the narrow horizontal spoke on large stars.
    start = 0 if count == 2 else math.pi / 2
    radius_x = (width - label_width) / 2 - 3
    radius_y = height / 2 - 35
    slots = [
        (
            width / 2 + radius_x * math.cos(start - i * math.tau / count),
            height / 2 + radius_y * math.sin(start - i * math.tau / count),
        )
        for i in range(count)
    ]

    def place(order):
        return {center: (width / 2, height / 2), **dict(zip(order, slots))}

    def cost(order):
        points = place(order)
        total = 0.0
        for u, v in links:
            a, b = points[u], points[v]
            length = _length(a, b)
            total += length
            for k, (x, y) in points.items():
                if k not in (u, v):
                    if (
                        min(a[0], b[0]) - 10 <= x <= max(a[0], b[0]) + 10
                        and min(a[1], b[1]) - 10 <= y <= max(a[1], b[1]) + 10
                    ):
                        total += max(0.0, 52 - abs(_cross(a, b, (x, y))) / max(1, length)) * 12
        for a, b in combinations(links, 2):
            if len(set(a + b)) == 4 and _intersects(tuple(points[k] for k in a), tuple(points[k] for k in b)):
                total += 350
        return total

    # Small bounded panels can be ordered deterministically with pairwise swaps.
    best = cost(ring)
    for _ in range(count):
        winner = ring
        for i, j in combinations(range(count), 2):
            trial = ring[:]
            trial[i], trial[j] = trial[j], trial[i]
            value = cost(trial)
            if value < best - 0.01:
                winner, best = trial, value
        if winner is ring:
            break
        ring = winner
    return place(ring)


def _curve(a, b, c, d):
    def point(t):
        s = 1 - t
        return tuple(s**3 * a[i] + 3 * s * s * t * b[i] + 3 * s * t * t * c[i] + t**3 * d[i] for i in (0, 1))

    return [point(t / 24) for t in range(25)]


def _routes(start, end):
    if start is end:
        for sign_x, sign_y in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            x, y = start.x, start.y
            a = (x + sign_x * start.w * 0.19, y + sign_y * (start.h / 2 + 1))
            d = (x + sign_x * (start.w / 2 + 2), y + sign_y * start.h * 0.09)
            yield a, (a[0], a[1] + sign_y * 65), (d[0] + sign_x * 59, d[1] + sign_y * 35), d
        return
    dx, dy = _unit((start.x, start.y), (end.x, end.y))
    distance = _length((start.x, start.y), (end.x, end.y))
    for bend in (0, 0.13, -0.13, 0.27, -0.27, 0.48, -0.48):
        offset = min(140, distance) * bend
        c1 = (
            start.x + (end.x - start.x) * 0.34 - dy * offset,
            start.y + (end.y - start.y) * 0.34 + dx * offset,
        )
        c2 = (
            start.x + (end.x - start.x) * 0.66 - dy * offset,
            start.y + (end.y - start.y) * 0.66 + dx * offset,
        )
        yield start.port(c1, 1), c1, c2, end.port(c2, 2)


def _route(start, end, boxes, label_size, placed, width, height):
    taken_labels = [label for _, label in placed]
    previous = [path for path, _ in placed]
    best = None
    for variant, control in enumerate(_routes(start, end)):
        path = _curve(*control)
        obstacles = [b for b in boxes if b is not start and b is not end]
        collisions = sum(box.contains(p, 2) for box in obstacles for p in path)
        outside = sum(not (1 < x < width - 1 and 1 < y < height - 1) for x, y in path)
        blocked = sum(box.contains(p, 1) for box in taken_labels for p in path)
        # Only compare sampled segments, keeping common terminal ports unpenalized.
        overlaps = sum(_length(a, b) < 4.5 for route in previous for a in path[3:-3:3] for b in route[3:-3:2])
        base = 900 * (collisions + outside) + 110 * blocked + 40 * overlaps + 3 * variant
        if best and base > best[0]:
            continue
        for at in (12, 10, 14, 8, 16, 6, 18):
            x, y = path[at]
            label = Box(x, y, *label_size)
            interferes = sum(label.overlaps(b, 3) for b in boxes) + sum(
                label.overlaps(b, 2) for b in taken_labels
            )
            # Reserve space around every terminal arrowhead, including this edge's own tip.
            interferes += sum(label.contains(route[-1], 10) for route in [path, *previous])
            borders = (
                label.x - label.w / 2 < 0
                or label.x + label.w / 2 > width
                or label.y - label.h / 2 < 0
                or label.y + label.h / 2 > height
            )
            interference = sum(label.contains(p, 1) for route in previous for p in route[1:-1:2])
            score = base + (interferes + borders) * 8000 + interference * 100 + 0.8 * abs(12 - at)
            if not best or score < best[0]:
                best = score, control, path, label
    return best[1:]


class RDFPanel(Flowable):
    """One unique glyph per concept and one directed, explicitly labeled path per triple."""

    def __init__(self, panel, nodes, edges, links, sheet_numbers, evidence_links, *, change=None):
        self.change = change
        super().__init__()
        self.panel, self.nodes, self.edges = panel, nodes, edges
        self.links, self.sheet_numbers, self.evidence_links = links, sheet_numbers, evidence_links

    def wrap(self, width, height):
        self.width = width
        count = len(self.panel["node_ids"])
        self.height = min(465, 180 + 33 * count) if self.edges else 60 + 65 * math.ceil(count / 3)
        return self.width, self.height

    def draw(self):
        c = self.canv
        ids = self.panel["node_ids"]
        portal = self.panel["portals"]
        focus = self.panel["focus_id"]
        max_width = min(120, self.width * 0.255)
        positions = _positions(ids, focus, self.edges, self.width, self.height, max_width)
        boxes, labels = {}, {}
        for key in ids:
            label = _lines(self.nodes[key]["label"], BOLD, 10.2, max_width - 13, 3)
            badge = f"OPEN GRAPH {self.sheet_numbers[portal[key]]:02}" if key in portal else ""
            node_width = max(stringWidth(line, BOLD, 10.2) for line in label) + 13
            if badge:
                node_width = max(node_width, stringWidth(badge, BOLD, 7.3) + 13)
            boxes[key] = Box(*positions[key], node_width, 11.8 * len(label) + 15 + bool(badge) * 12)
            labels[key] = label, badge

        placed, routes = [], []
        for edge in self.edges:
            words = _lines(edge["predicate"].replace("-", " ").replace("_", " "), FONT, 9.2, 78)
            label_size = (max(stringWidth(word, FONT, 9.2) for word in words) + 7, 11 * len(words) + 2)
            control, path, label = _route(
                boxes[edge["from_id"]],
                boxes[edge["to_id"]],
                list(boxes.values()),
                label_size,
                placed,
                self.width,
                self.height,
            )
            placed.append((path, label))
            routes.append((control, label, words, edge))
        line_color = {"added": WINE, "modified": INK}.get(self.change, LINE)
        for control, _, _, _ in routes:
            a, b, v, tip = control
            c.saveState()
            c.setStrokeColor(line_color)
            if self.change == "deleted":
                c.setDash(4, 3)
            c.setLineWidth(0.95)
            shaft = c.beginPath()
            shaft.moveTo(*a)
            shaft.curveTo(*b, *v, *tip)
            c.drawPath(shaft)
            dx, dy = _unit(v, tip)
            base = (tip[0] - dx * 8, tip[1] - dy * 8)
            head = c.beginPath()
            head.moveTo(*tip)
            head.lineTo(base[0] - dy * 3.4, base[1] + dx * 3.4)
            head.lineTo(base[0] + dy * 3.4, base[1] - dx * 3.4)
            head.close()
            c.setFillColor(line_color)
            c.drawPath(head, fill=1, stroke=0)
            c.restoreState()
        for key in ids:
            rect = boxes[key]
            x, y = rect.x - rect.w / 2, rect.y - rect.h / 2
            label, badge = labels[key]
            c.setFillColor(WINE if badge else INK if key == focus else NODE)
            c.roundRect(x, y, rect.w, rect.h, rect.h * 0.22, fill=1, stroke=0)
            c.setFillColor(PAPER if badge or key == focus else INK)
            c.setFont(BOLD, 10.2)
            top = rect.y + 5.9 * (len(label) - 1) + (6 if badge else 0) - 3.4
            for i, line in enumerate(label):
                c.drawCentredString(rect.x, top - 11.8 * i, line)
            if badge:
                c.setFont(BOLD, 7.3)
                c.drawCentredString(rect.x, y + 6, badge)
            if key in self.links:
                c.linkRect("", self.links[key], (x, y, x + rect.w, y + rect.h), relative=1, thickness=0)
        for _, label, words, edge in routes:
            x, y = label.x - label.w / 2, label.y - label.h / 2
            c.setFillColor(PAPER)
            c.roundRect(x, y, label.w, label.h, 3, fill=1, stroke=0)
            c.setFont(FONT, 9.2)
            c.setFillColor(INK)
            for i, word in enumerate(words):
                c.drawCentredString(label.x, label.y + 5.5 * (len(words) - 1) - 3.1 - 11 * i, word)
            if edge["id"] in self.evidence_links:
                c.linkRect(
                    "",
                    self.evidence_links[edge["id"]],
                    (x, y, x + label.w, y + label.h),
                    relative=1,
                    thickness=0,
                )
