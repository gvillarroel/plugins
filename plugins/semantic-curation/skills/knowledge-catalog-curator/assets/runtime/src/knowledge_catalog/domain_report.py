"""Create an offline, source-linked PDF from one editorial domain snapshot."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .domain_rdf_graph import connected_groups, connected_projection, partition_graph, project_graph
from .domain_report_approval import project_edition
from .domain_report_connections import Connections, sentence_parts
from .domain_report_examples import DefinitionExamples, taxonomy_views
from .domain_report_diagrams import STATES, evidence_diagrams, structure_diagrams
from .domain_report_hierarchy import build_report_hierarchy
from .domain_report_rdf import RDFPanel
from .domain_schema_review import relation_key, source_relation_witnesses
from .domain_source_vocabulary import source_vocabulary
from .domain_specimens import validate_specimens

INK = "#333e48"
MUTED = "#696969"
BRAND = "#9e1b32"
RULE = "#cfcfcf"
TINT = "#ffccd5"
PALE = "#f7f7f7"
FONT = "KCReportOpenSans"
BOLD = "KCReportOpenSansBold"
ARROWS = "KCReportArrows"
MATH = "KCReportMath"
INLINE_SYMBOLS = str.maketrans({
    "→": f'<font name="{ARROWS}">&#8594;</font>',
    **{c: f'<font name="{MATH}">&#{ord(c)};</font>' for c in "\u2061⋅⋯"},
})
LEFT = 44
PAGE_W, PAGE_H = A4
GROUPS = {
    "source": "Sources",
    "taxonomy": "Taxonomy records",
    "ontology": "Ontology classes",
    "glossary": "Glossary terms",
    "context": "Contexts",
    "evaluation": "Evaluations",
    "operator": "Operators",
}


def _register_fonts():
    if FONT not in pdfmetrics.getRegisteredFontNames():
        folder = Path(__file__).parent / "fonts"
        pdfmetrics.registerFont(TTFont(FONT, str(folder / "open-sans-regular.ttf")))
        pdfmetrics.registerFont(TTFont(BOLD, str(folder / "open-sans-bold.ttf")))
        pdfmetrics.registerFont(TTFont(ARROWS, str(folder / "space-grotesk-arrows.ttf")))
        pdfmetrics.registerFont(TTFont(MATH, str(folder / "dejavu-sans-math-symbols.ttf")))


def _text(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value or ""))


def _count_label(count, singular, plural=None):
    label = singular if count == 1 else plural or singular + "s"
    return f"{count} {label}"


def _markup(value):
    text = escape(_text(value)).replace("\r\n", "\n").replace("\n", "<br/>")
    # Embedded subsets preserve the original code points in text and citations,
    # including the zero-width mathematical function application character.
    return text.translate(INLINE_SYMBOLS)


def _http(value):
    url = _text(value)
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc and not re.search(r"[\x00-\x20]", url):
            return url
    except ValueError:
        pass
    return ""


def _link(url, label):
    if not _http(url):
        return _markup(label)
    return f'<a href={quoteattr(url)} color="{BRAND}">{_markup(label)}</a>'


def _style(name, size, leading, font=FONT, color=INK, **kw):
    return ParagraphStyle(
        name,
        fontName=font,
        fontSize=size,
        leading=leading,
        textColor=colors.HexColor(color),
        splitLongWords=True,
        alignment=TA_LEFT,
        **kw,
    )


STYLES = {
    "hero": _style("Report title", 33, 39, BOLD, spaceAfter=8, keepWithNext=True),
    "lead": _style("Overview", 11, 16.5, spaceAfter=12),
    "eyebrow": _style("Kicker", 8, 12, BOLD, BRAND, spaceAfter=5, keepWithNext=True),
    "section": _style("Section", 20, 25, BOLD, spaceBefore=8, spaceAfter=5, keepWithNext=True),
    "glossary-group": _style("Glossary group", 15, 19, BOLD, spaceBefore=6, spaceAfter=4, keepWithNext=True),
    "deck": _style("Section note", 9.4, 14, color=MUTED, spaceAfter=8),
    "title": _style("Record", 12.3, 15.7, BOLD, spaceBefore=3, spaceAfter=2, keepWithNext=True),
    "body": _style("Body", 9.8, 14, spaceAfter=2),
    "small": _style("Metadata", 8.1, 12, color=MUTED, spaceAfter=3),
    "cite": _style("Quoted passage", 8.3, 11, color=MUTED, leftIndent=8, spaceBefore=1, spaceAfter=2),
    "class-label": _style("Graph class", 9.2, 12.1, BOLD),
    "definition": _style("Graph definition", 9.2, 12.1),
}


def _p(text, style="body"):
    return Paragraph(_markup(text), STYLES[style])


def _reader_field(label, markup, style="body"):
    """Use a common label and reading order across reader glossary entries."""
    return Paragraph(f'<font name="{BOLD}">{_markup(label)}</font> · {markup}', STYLES[style])


def _report_source(google_table, google_location):
    if not google_table:
        return _reader_field("Report source", "Editorial workspace", "small")
    table = re.fullmatch(r"//bigquery\.googleapis\.com/projects/([^/]+)/datasets/([^/]+)/tables/([^/]+)", google_table)
    if not table:
        return _reader_field("Google BigQuery editorial ledger", _markup(google_table), "small")
    project, dataset, name = table.groups()
    query = urlencode({"project": project, "p": project, "d": dataset, "t": name, "page": "table"})
    reference = _link("https://console.cloud.google.com/bigquery?" + query, ".".join(table.groups()))
    if google_location:
        reference += " · " + _markup(google_location)
    return _reader_field("Google BigQuery editorial ledger", reference, "small")


def _approval_tag(status):
    return f' &nbsp; <font name="{BOLD}" size="8" color="{BRAND}">Pending approval</font>' if status == "pending" else ""


def _topic_tag(bundle, kind, identity):
    marks = bundle.get("report_approval", {})
    status = marks.get(f"topic/{bundle['topic_id']}/{kind}/{identity}")
    return _approval_tag(status if status else bundle.get("analysis_approval") if not bundle.get("partial_approval") else None)


def _by_title(item):
    return _text(item["title"]).casefold(), item["id"]


class _Report(SimpleDocTemplate):
    def afterFlowable(self, flowable):
        if atlas_page := getattr(flowable, "atlas_page", None):
            pages, panel_id = atlas_page
            pages[panel_id] = self.page
        if entry := getattr(flowable, "vocabulary_entry", None):
            index, label, key = entry
            index.entries.append((label, self.page, key))
        key = getattr(flowable, "section_key", "")
        if key:
            if not getattr(flowable, "outline_level", 0):
                self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.getPlainText(), key, getattr(flowable, "outline_level", 0), False)


class _CitationTable(Table):
    """Move a complete citation row to the next page before splitting an oversized row."""

    def split(self, availWidth, availHeight):
        self.splitInRow = bool(getattr(getattr(self, "_frame", None), "_atTop", False))
        return super().split(availWidth, availHeight)


def _section(story, title, key, note=""):
    story.append(CondPageBreak(100))
    heading = _p(title, "section")
    heading.section_key = "section-" + key
    story.append(heading)
    if note:
        story.append(_p(note, "deck"))


def _glossary_section(story, title, key, note=""):
    story.append(CondPageBreak(92))
    heading = Paragraph(f'<a name="section-{key}"/>{_markup(title)}', STYLES["glossary-group"])
    heading.section_key = "section-" + key
    heading.outline_level = 1
    story.append(heading)
    if note:
        story.append(_p(note, "small"))


class _Inventory(Flowable):
    """One horizontal scale for all populated record kinds."""

    def __init__(self, groups, *, reviewed_topics=False):
        super().__init__()
        self.title = "Catalog records included in this report" if reviewed_topics else "Record inventory"
        self.rows = [(label, len(groups[kind])) for kind, label in GROUPS.items() if groups[kind]]

    def wrap(self, width, height):
        self.width = width
        self.height = 27 + 15 * len(self.rows)
        return width, self.height

    def draw(self):
        c = self.canv
        c.setFont(BOLD, 9)
        c.setFillColor(BRAND)
        c.drawString(0, self.height - 10, self.title)
        maximum = max((n for _, n in self.rows), default=1)
        start, end = 118, self.width - 31
        for index, (kind, count) in enumerate(self.rows):
            y = self.height - 26 - index * 15
            c.setFillColor(INK)
            c.setFont(FONT, 8.9)
            c.drawString(0, y, "Catalog class records" if kind == GROUPS["ontology"] else kind)
            c.setFillColor(PALE)
            c.roundRect(start, y + 1, end - start, 5, 2, fill=1, stroke=0)
            c.setFillColor(BRAND)
            c.roundRect(start, y + 1, (end - start) * count / maximum, 5, 2, fill=1, stroke=0)
            c.setFont(BOLD, 9)
            c.drawRightString(self.width - 3, y, str(count))


def _short(value, width, font, size):
    text = " ".join(_text(value).split())
    if pdfmetrics.stringWidth(text, font, size) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if pdfmetrics.stringWidth(text[:mid] + "…", font, size) <= width:
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + "…"


def _review_note(reason):
    return {
        "historical_verified": "A newer source version is available. Review the passage again.",
        "definition_changed": "The definition has changed since this passage was reviewed.",
        "uncited": "No source passage is registered for this definition.",
        "missing_definition": "The glossary record has no definition.",
        "missing_document_version": "The cited document version is unavailable.",
        "pinned_version_missing": "The cited document version is unavailable.",
        "document_digest_mismatch": "The saved document differs from its pinned version.",
        "missing_locator": "The cited passage could not be located.",
        "locator_missing_or_ambiguous": "The cited passage could not be uniquely located.",
        "quotation_mismatch": "The quotation could not be verified in the cited passage.",
    }.get(reason, "The supporting passage needs editorial review.")


def _record(item, sources, parents=None, anchor=None, glossary_entry=None, *, reader_connections=None):
    title, description = item["title"], item.get("description")
    evidence = item.get("evidence") or {}
    if glossary_entry is not None:
        if (glossary_entry["domain_id"], glossary_entry["id"], glossary_entry["definition"]) != (
            item["domain_id"], item["id"], item["description"],
        ):
            raise ValueError("The glossary evidence belongs to a different domain or definition.")
        evidence = glossary_entry["definition_citation"] or {}
    parent = (parents or {}).get(evidence.get("target_id"))
    heading = _markup(title) + _approval_tag(item.get("approval_status"))
    if anchor:
        heading = f'<a name="{anchor}"/>' + heading
    if parent:
        heading += f' &nbsp; <font name="{FONT}" size="8.3" color="{MUTED}">/ &nbsp;{_markup(parent)}</font>'
    content = [Paragraph(heading, STYLES["title"])]
    if description:
        content.append(_p(description))
    if reader_connections:
        content.extend(reader_connections)
    if evidence:
        source = sources.get(evidence.get("source_id"))
        if source:
            number, record = source
            doc = record.get("document") or {}
            link = f'<a href="#src-{number}" color="{BRAND}">Source {number:02d}</a>'
            locator = _markup(evidence.get("locator"))
            digest = evidence.get("sha256", "")
            version = " · " + _markup(digest) if digest and digest != doc.get("sha256") else ""
            quote = _markup(evidence.get("quote"))
            if reader_connections is None:
                content.append(Paragraph(f"{link} · {locator}{version} &nbsp; “{quote}”", STYLES["cite"]))
            else:
                content.append(_reader_field("Source passage", f"“{quote}” &nbsp; {link} · {locator}{version}", "small"))
    elif glossary_entry is not None:
        content.append(_p(_review_note(glossary_entry["definition_status"]), "cite"))
    elif item.get("reference"):
        content.append(Paragraph(_link(item["reference"], item["reference"]), STYLES["small"]))
    if glossary_entry is not None:
        claims = defaultdict(list)
        for cite in glossary_entry["supporting_passages"]:
            if (cite["domain_id"], cite["term_id"], cite["definition_sha256"], cite["version_status"]) != (
                item["domain_id"], item["id"], glossary_entry["definition_sha256"], "current",
            ) or cite["source_id"] not in sources:
                raise ValueError("The glossary passage does not belong to this definition and current domain.")
            claims[cite["claim_id"]].append(cite)
        names = Counter(citations[0]["question"] for citations in claims.values())
        for claim_id, citations in claims.items():
            question = citations[0]["question"]
            label = question if names[question] == 1 else f"{question} · {claim_id}"
            header = f"<b>{_markup(label)}</b>"
            rows = []
            for cite in citations:
                number = sources[cite["source_id"]][0]
                link = f'<a href="#src-{number}" color="{BRAND}">Supporting source {number:02d}</a>'
                rows.append(f'{link} · {_markup(cite["locator"])} &nbsp; “{_markup(cite["quote"])}”')
            if len(rows) == 1:
                content.append(Paragraph(header + "<br/>" + rows[0], STYLES["cite"]))
            else:
                # Keep the question with its first quotation and repeat it if the group spans pages.
                content.append(_CitationTable(
                    [[Paragraph(text, STYLES["cite"])] for text in [header, *rows]],
                    colWidths=["100%"], repeatRows=1, splitInRow=1, hAlign="LEFT",
                    style=[(side+"PADDING",(0,0),(-1,-1),0) for side in ("TOP","BOTTOM","LEFT","RIGHT")],
                ))
        for issue in glossary_entry["review_issues"]:
            content.append(_p(f"Supporting claim {issue['claim_id']} · {_review_note(issue['reason'])}", "cite"))
    if item.get("access"):
        content.append(_p(item["access"], "small"))
    content.append(Spacer(1, 3))
    return KeepTogether(content)


def _source(number, item, operators, first_identical=None, vocabulary_links=()):
    doc = item.get("document") or {}
    url = doc.get("url") or item.get("reference", "")
    title = (
        f'<a name="src-{number}"/><font color="{BRAND}">{number:02d}</font> &nbsp; {_markup(item["title"])}'
        + _approval_tag(item.get("approval_status"))
    )
    content = [Paragraph(title, STYLES["title"])]
    if item.get("description") and not doc:
        content.append(_p(item["description"], "body"))
    if url:
        content.append(Paragraph(_link(url, url), STYLES["small"]))
    metadata = []
    if item.get("subtype"):
        metadata.append(item["subtype"])
    if doc.get("fetched_at"):
        metadata.append("Captured " + doc["fetched_at"][:10])
    if doc.get("passage_count") is not None:
        metadata.append(f"{doc['passage_count']} passages")
    operator_id = item.get("operator_id")
    if operator_id:
        metadata.append("Operator: " + operators.get(operator_id, operator_id))
    if metadata:
        content.append(_p("  ·  ".join(metadata), "small"))
    if first_identical is not None:
        content.append(Paragraph(
            f'Identical captured text to <a href="#src-{first_identical}" color="{BRAND}">Source {first_identical:02d}</a>.',
            STYLES["small"],
        ))
    if item.get("access"):
        content.append(_p(item["access"], "small"))
    if vocabulary_links:
        content.append(Paragraph(" · ".join(vocabulary_links), STYLES["small"]))
    content.append(Spacer(1, 9))
    return KeepTogether(content)


def _comparison_guide(text):
    body = _text(text).casefold()
    return (
        "compare features" in body
        or "feature matrix" in body
        or "feature comparison" in body
        or all(state in body for state in ("documented", "conditional", "unsupported", "unverified"))
    )


def _report_groups(snapshot):
    items = snapshot["items"]
    excluded_taxa = {
        i["id"]
        for i in items
        if i["kind"] == "taxonomy"
        and (
            i.get("assessment")
            or i.get("subtype") in {"Comparison family", "Comparison dimension", "Feature assessment"}
        )
    }
    excluded_taxa.update((i.get("evidence") or {}).get("target_id") for i in items if i.get("assessment"))
    groups = {kind: [] for kind in GROUPS}
    comparison_sources = set()
    for item in items:
        if item.get("domain_id") != snapshot["domain"]["id"]:
            raise ValueError("The report contains a record outside the selected domain.")
        if item["kind"] == "taxonomy" and item["id"] in excluded_taxa:
            comparison_sources.add((item.get("evidence") or {}).get("source_id"))
            continue
        if excluded_taxa and item["kind"] == "context" and _comparison_guide(item.get("description")):
            continue
        groups[item["kind"]].append(item)
    # Captured documents used exclusively by omitted assessments need no bibliography entry.
    cited = {(i.get("evidence") or {}).get("source_id") for records in groups.values() for i in records}
    for entry in snapshot.get("glossary_evidence", {}).values():
        cited.update(c["source_id"] for c in entry["supporting_passages"])
    for bundle in snapshot.get("ontology_models", {}).values():
        cited.update(s["source_id"] for s in bundle["sources"])
    omitted_sources = comparison_sources - cited
    groups["source"] = [
        i
        for i in groups["source"]
        if not i.get("document") or i["id"] not in omitted_sources or i.get("operator_id") or i.get("access")
        or i.get("approval_status") == "pending"
    ]
    for items in groups.values():
        items.sort(key=_by_title)
    return groups, bool(excluded_taxa)


def report_snapshot(store, domain_id, expected_revision=None):
    from .domain_approval import attach_approval_delta
    from .domain_glossary_export import glossary_entries
    from .domain_ontology import _corpus_changes, _inventory, current_ontology_models
    from .domain_report_delta_taxonomy import attach_taxonomy_witnesses
    from .domains import _revision

    with store._transaction() as conn:
        snapshot = store._snapshot(conn, domain_id)
        if expected_revision is not None:
            _revision(snapshot["domain"], expected_revision)
        if snapshot["domain"]["counts"]["glossary"]:
            snapshot["glossary_evidence"] = glossary_entries(conn, domain_id)
        snapshot["ontology_models"] = current_ontology_models(conn, domain_id)
        snapshot["source_vocabularies"] = {
            key: source_vocabulary(bundle, conn) for key, bundle in snapshot["ontology_models"].items()
        }
        inventory = _inventory(conn, domain_id)
        for bundle in snapshot["ontology_models"].values():
            changes = _corpus_changes(bundle["sources"], inventory)
            bundle["corpus_changed"] = bool(changes)
            bundle["corpus_changes"] = changes
        attach_approval_delta(conn, store, snapshot)
        attach_taxonomy_witnesses(conn, snapshot)
        return snapshot


def _catalog_graph(records, sources, witnesses):
    ids = {record["id"] for record in records}
    edges = []
    for record in records:
        evidence = record.get("evidence") or {}
        if evidence.get("relation") == "is_a" and evidence.get("target_id") in ids:
            edges.append(
                {
                    "id": record["id"],
                    "from_id": record["id"],
                    "predicate": "is_a",
                    "to_id": evidence["target_id"],
                    "evidence_count": int(
                        evidence.get("source_id") in sources and evidence == witnesses.get(record["id"])
                    ),
                }
            )
    return connected_projection({
        "title": "Catalog classes",
        "nodes": [{"id": record["id"], "label": record["title"]} for record in records],
        "edges": edges,
    })


class _ReportAtlas:
    def __init__(self, graph, definitions, prefix, descriptions, *, catalog=False, schema=False):
        self.graph = graph
        self.panels = partition_graph(graph)
        self.groups = connected_groups(graph)
        self.panel_pages = {}
        self.prefix = prefix
        self.definitions = definitions
        self.descriptions = descriptions
        self.catalog = catalog
        self.schema = schema
        self.nodes = {node["id"]: node for node in graph["nodes"]}
        self.edges = {edge["id"]: edge for edge in graph["edges"]}
        self.numbers = {panel["id"]: i for i, panel in enumerate(self.panels, 1)}
        self.title_counts = Counter(panel["title"] for panel in self.panels)
        self.evidence_links = {
            edge["id"]: definitions[edge["from_id"]] if catalog else f"rdf-{prefix}-edge-{i}"
            for i, edge in enumerate(graph["edges"], 1)
        }
        self.evidence_anchors = {
            (e["from_id"], e["predicate"], e["to_id"]): self.evidence_links[e["id"]] for e in graph["edges"]
        }

    def key(self, panel_id):
        return f"rdf-{self.prefix}-{panel_id}"

    def component_key(self, group):
        return self.key("component-" + quote(group["anchor_id"], safe=""))

    def link(self, panel_id, label):
        return f'<a href="#section-{self.key(panel_id)}" color="{BRAND}">{_markup(label)}</a>'

    def draw_omissions(self, story, *, technical, multiple_atlases):
        omitted = self.graph.get("omitted_nodes", [])
        if not omitted:
            return
        sorted_nodes = sorted(omitted, key=lambda item: (item["label"].casefold(), item["id"]))
        labels = {
            row["id"]: f'<a href="#{self.definitions[row["id"]]}" color="{BRAND}">{_markup(row["label"])}</a>'
            for row in sorted_nodes
        }
        if not technical:
            title = "Orphan concepts"
            if multiple_atlases:
                title += f" · {self.graph['title']}"
            _section(story, title, self.key("omissions"))
            for row in sorted_nodes:
                description = self.descriptions.get(row["id"]) or "No definition has been recorded."
                story.append(Paragraph(labels[row["id"]] + " — " + _markup(description), STYLES["body"]))
            return
        _section(story, "Graph omissions", self.key("omissions"), self.graph["title"])
        story.append(_p(
            f"{_count_label(len(omitted), 'concept')} omitted. A graph connection requires a cited "
            "relationship to a different concept. Select a term for its definition.",
            "small",
        ))
        by_reason = defaultdict(list)
        for row in sorted_nodes:
            by_reason[row["reason"]].append(labels[row["id"]])
        explanations = {
            "schema_review_required": "The source relationships still need schema review",
            "scoped_canonical_relations_only": "Connections apply only to specific specimens or conditions",
            "source_relations_only": "Source-level connections await a reviewed schema relationship",
            "no_recorded_relation": "No relationship has been recorded",
            "no_supported_neighbor": "No cited relationship connects this term to another concept",
        }
        for reason, names in sorted(by_reason.items()):
            reason_text = explanations.get(reason, reason.replace("_", " ").capitalize())
            story.append(Paragraph(f"{_markup(reason_text)} · " + " · ".join(names), STYLES["small"]))

    def examples(self, panel):
        """Distinguish continuations in the index using concepts actually drawn on that sheet."""
        ids = panel["node_ids"]
        if "title_node_ids" in panel:
            # A sheet that combines branches has no single root. Give the other
            # visible names in the index so every fragment can be looked up.
            seen = {self.nodes[key]["label"].casefold() for key in panel["title_node_ids"]}
            others = []
            for key in sorted(ids, key=lambda key: (self.nodes[key]["label"].casefold(), key)):
                label = self.nodes[key]["label"].casefold()
                if label not in seen:
                    seen.add(label)
                    others.append(key)
            return others
        if self.title_counts[panel["title"]] == 1:
            return []
        if not panel["edge_ids"]:
            return list(dict.fromkeys((ids[0], ids[-1])))
        neighbors = {key: set() for key in ids}
        for edge_id in panel["edge_ids"]:
            edge = self.edges[edge_id]
            a, b = edge["from_id"], edge["to_id"]
            neighbors[a].add(b)
            neighbors[b].add(a)

        def rank(key):
            return -len(neighbors[key]), self.nodes[key]["label"].casefold(), key

        remaining = set(ids)
        representatives = []
        while remaining:
            root = min(remaining, key=rank)
            representatives.append(root)
            remaining.remove(root)
            queue = [root]
            while queue:
                children = neighbors[queue.pop()] & remaining
                remaining -= children
                queue.extend(children)
        if len(representatives) == 1:
            return sorted((key for key in ids if key != panel["focus_id"]), key=rank)[:2]
        return representatives[:3]

    def draw(self, story, panel, *, opening=False, directories=True):
        number = self.numbers[panel["id"]]
        overview = number == 1
        section = (
            ("Ontology schema" if self.schema else "Ontology connections") if overview else panel["title"]
        )
        if not overview and self.title_counts[section] > 1:
            section = f"{section} · Graph {number:02}"
        _section(story, section, self.key(panel["id"]))
        story[-1].atlas_page = self.panel_pages, panel["id"]
        story.append(
            _p(f"GRAPH {number:02} / {len(self.panels):02}    ·    {self.graph['title']}", "eyebrow")
        )
        count = len(panel["edge_ids"])
        if opening:
            note = "Arrows point from subtype to parent." if self.catalog else ""
        elif self.catalog:
            note = "Catalog class records. Arrows point from a subtype to its stored parent."
        elif self.schema:
            note = "Arrows name relationships between reusable concepts. Supported combinations can vary by specimen."
        else:
            note = "Each arrow reads from subject through predicate to object."
        if not count:
            note = "These concepts have no recorded relationship on this sheet."
        if note:
            story.append(_p(note, "deck"))
        if overview:
            if opening and len(self.panels) > 1:
                totals = (
                    f"{len(panel['node_ids'])} of {len(self.nodes)} visible concepts · "
                    f"{count} of {len(self.edges)} sourced relationships"
                )
            else:
                totals = (
                    f"{_count_label(len(self.nodes), 'visible concept')} · "
                    f"{_count_label(len(self.edges), 'directed relationship')} across this graph"
                )
            story.append(_p(totals, "small"))
        links = {
            node: "section-" + self.key(panel["portals"][node])
            if node in panel["portals"]
            else self.definitions[node]
            for node in panel["node_ids"]
        }
        story.append(
            RDFPanel(
                panel,
                self.nodes,
                [self.edges[i] for i in panel["edge_ids"]],
                links,
                self.numbers,
                self.evidence_links,
            )
        )
        if panel["portals"]:
            story.append(
                _p("Burgundy nodes open the numbered graph. Other nodes open their definitions.", "small")
            )
        if count:
            story.append(
                _p(
                    "Select a predicate to open the stored class record."
                    if self.catalog
                    else "Select a predicate to see the source references for that relationship.",
                    "small",
                )
            )
        navigation = (
            [f'<a href="#section-domain-map" color="{BRAND}">Domain map</a>'] if opening else []
        )
        if overview and self.graph.get("omitted_nodes"):
            label = "Omitted concepts" if directories else "Orphan concepts"
            navigation.append(self.link("omissions", f"{label} ({len(self.graph['omitted_nodes'])})"))
        if overview and directories and len(self.groups) > 1:
            navigation.append(self.link("components", f"Connected groups ({len(self.groups)})"))
        if len(self.panels) > 1:
            if directories:
                navigation.append(self.link("index", "Graph index"))
            if not overview:
                navigation.append(self.link(self.panels[0]["id"], "Overview"))
            for direction, label in (("previous_id", "Previous"), ("next_id", "Next")):
                target = panel[direction]
                if target:
                    navigation.append(self.link(target, f"{label} graph {self.numbers[target]:02}"))
        if navigation:
            story.append(Paragraph(" &nbsp; · &nbsp; ".join(navigation), STYLES["body"]))
        focus = panel["focus_id"]
        if focus and focus in panel["portals"] and not overview:
            story.append(
                Paragraph(
                    f'<a href="#{self.definitions[focus]}" color="{BRAND}">Definition · {_markup(self.nodes[focus]["label"])}</a>',
                    STYLES["small"],
                )
            )

    def draw_index(self, story):
        _section(story, "Ontology graph index", self.key("index"), self.graph["title"])
        if len(self.groups) > 1:
            story.append(Paragraph(self.link("components", f"Connected groups ({len(self.groups)})"), STYLES["body"]))
        groups_by_node = {node: i for i, g in enumerate(self.groups) for node in g["node_ids"]}
        labels = [g["representative"]["from_label"] for g in self.groups]
        label_counts = Counter(labels)
        for panel in self.panels:
            number = self.numbers[panel["id"]]
            label = "Overview" if number == 1 else panel["title"]
            value = self.link(panel["id"], f"{number:02}   {label}")
            entry = [Paragraph(value, STYLES["body"])]
            examples = self.examples(panel)
            if examples:
                entry.append(_p("   ·   ".join(self.nodes[key]["label"] for key in examples), "small"))
            members = sorted({groups_by_node[node] for node in panel["node_ids"]})
            if len(members) > 1:
                links = []
                for i in members:
                    group = self.groups[i]
                    label = labels[i] if label_counts[labels[i]] == 1 else f"{labels[i]} ({group['anchor_id']})"
                    links.append(_internal(self.component_key(group), label))
                entry.append(Paragraph("Connected groups · " + " · ".join(links), STYLES["small"]))
            story.append(KeepTogether(entry))

    def draw_components(self, story):
        if len(self.groups) < 2:
            return
        block = []
        _section(block, "Connected groups in the ontology", self.key("components"), self.graph["title"])
        block.append(_p(
            f"{len(self.nodes)} concepts form {len(self.groups)} groups. Within a group, a path connects every "
            "pair when arrows are followed in either direction. Each example keeps its published direction.",
            "small",
        ))
        block.append(_ComponentTable(self))
        links = [self.link("index", "Graph index")] if len(self.panels) > 1 else []
        if self.graph.get("omitted_nodes"):
            links.append(self.link("omissions", "Omitted concepts"))
        if links:
            block.append(Paragraph(" · ".join(links), STYLES["small"]))
        story.append(KeepTogether(block))


class _ComponentTable(Flowable):
    """Resolve the printed folios after the atlas sheets have been laid out."""
    def __init__(self, atlas):
        super().__init__()
        self.atlas = atlas

    def wrap(self, width, height):
        atlas = self.atlas
        panel_for = {}
        for panel in atlas.panels:
            for key in panel["edge_ids"]:
                e = atlas.edges[key]
                panel_for.setdefault((e["from_id"], e["predicate"], e["to_id"]), panel["id"])
        rows = [[_p(h, "eyebrow") for h in ("Example relationship", "Concepts", "Arrows", "Atlas sheet")]]
        examples = [group["representative"] for group in atlas.groups]
        names = Counter((e["from_label"], e["predicate"], e["to_label"]) for e in examples)
        for group in atlas.groups:
            e = group["representative"]
            panel_id = panel_for[e["from_id"], e["predicate"], e["to_id"]]
            predicate = e["predicate"].replace("-", " ").replace("_", " ")
            reading = f"{e['from_label']} → {predicate} → {e['to_label']}"
            bookmark = atlas.component_key(group)
            example = f'<a name="{bookmark}"/>' + atlas.link(panel_id, reading)
            if names[e["from_label"], e["predicate"], e["to_label"]] > 1:
                example += "<br/>" + _markup(f"Subject ID · {e['from_id']}   Object ID · {e['to_id']}")
            sheet = f"Graph {atlas.numbers[panel_id]:02} · p. {atlas.panel_pages[panel_id]}"
            rows.append([Paragraph(example, STYLES["small"]),
                         _p(group["node_count"], "small"), _p(group["edge_count"], "small"),
                         Paragraph(atlas.link(panel_id, sheet), STYLES["small"])])
        self.table = Table(rows, colWidths=[width*f for f in (0.56, 0.13, 0.11, 0.20)], repeatRows=1,
                           style=[("VALIGN",(0,0),(-1,-1),"TOP"),
                                  ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor(PALE)])])
        return self.table.wrap(width, height)

    def split(self, width, height):
        return self.table.splitOn(self.canv, width, height)

    def draw(self):
        self.table.drawOn(self.canv, 0, 0)


class _VocabularyIndex(Flowable):
    """The alphabetical index is laid out after its entries have been printed."""

    def __init__(self):
        super().__init__()
        self.entries = []

    def wrap(self, width, height):
        cells = [
            Paragraph(_internal(key, f"{label} · p. {page}"), STYLES["small"])
            for label, page, key in sorted(self.entries, key=lambda entry: entry[0].casefold())
        ]
        rows = [cells[i:i+2] for i in range(0, len(cells), 2)]
        self.table = Table(rows, colWidths=[width / 2] * 2, style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
        ])
        return self.table.wrap(width, height)

    def split(self, width, height):
        return self.table.splitOn(self.canv, width, height)

    def draw(self):
        self.table.drawOn(self.canv, 0, 0)


def _internal(key, label):
    return f'<a href="#{key}" color="{BRAND}">{_markup(label)}</a>'


def _passage_key(sha256, record):
    """A citation can recur in different assignments of identical captured text."""
    if (re.fullmatch(r"[0-9a-f]{64}", sha256 or "") and record.get("sha256", sha256) == sha256
            and record.get("locator") and record.get("quote")):
        return sha256, record["locator"], record["quote"]
    return None


class _VocabularyDirectory:
    def __init__(self, data, topic, index, sources, include_specimens, multiple_topics):
        self.prefix = f"vocab-{index}"
        self.code_prefix = f"{index + 1}." if multiple_topics else ""
        self.topic = topic
        self.revision = data["analysis_revision"]
        self.groups = sorted(data["groups"], key=lambda s: (sources.get(s["source_id"], (float("inf"),))[0], s["source_id"]))
        self.source_links = {}
        self.by_concept = defaultdict(list)
        self.sources = sources
        self.specimens = {s["id"]: s["label"] for s in topic["subjects"]} if include_specimens else {}
        self.definitions = {n["id"]: n["anchor"] for cat in topic["categories"] for n in cat["nodes"]}
        if include_specimens:
            self.definitions.update({n["id"]: n["anchor"] for n in topic["instance_records"]})
        self.index = _VocabularyIndex()
        for i, group in enumerate(self.groups, 1):
            sid = group["source_id"]
            prefix, code = self.source_key(i, sid)
            self.source_links[sid] = _internal(prefix, f"Source vocabulary · {topic['id']}")
            for j, term in enumerate(group["terms"], 1):
                label = f"{term['label']} ({code}.T{j})"
                link = _internal(f"{prefix}-t{j}", label)
                for mapping in term["mappings"]:
                    self.by_concept[mapping["canonical_id"]].append(link)

    def source_key(self, i, sid):
        source = self.sources.get(sid)
        code = f"S{source[0]:02}" if source else f"A{i:02}"
        return f"{self.prefix}-s{i}", self.code_prefix + code

    def index_link(self, label="Source vocabulary"):
        return _internal("section-" + self.prefix + "-index", label)

    def draw(self, story):
        if not self.groups:
            return
        story.append(PageBreak())
        note = f"{self.topic['label']} · {self.topic['id']} · Analysis revision {self.revision}"
        if self.topic.get("analysis_approval") == "pending":
            note += " · Source analysis pending approval"
        _section(story, "Source vocabulary", self.prefix, note)
        count = sum(len(g["terms"]) for g in self.groups)
        story.append(_p(
            f"{_count_label(count, 'source term')} across {_count_label(len(self.groups), 'source assignment')}. "
            "Each term has a broader, narrower, related, distinct or unresolved alignment. "
            "The same label can have a different reading in another source.", "small"))
        story.append(Paragraph(self.index_link("Alphabetical index with page numbers"), STYLES["body"]))
        for i, group in enumerate(self.groups, 1):
            sid = group["source_id"]
            prefix, code = self.source_key(i, sid)
            source = self.sources.get(sid)
            label = f"Source {source[0]:02}" if source else f"Archived source {i}"
            register = _internal(f"src-{source[0]}", label) if source else _markup(label)
            story.append(CondPageBreak(135))
            story.append(Paragraph(f'<a name="{prefix}"/>{register} · {_markup(group["title"])}', STYLES["title"]))
            story.append(_p(f"{sid} · SHA-256 {group['sha256'] or 'unrecorded'}", "small"))
            current_digest = ((source[1].get("document") or {}).get("sha256") if source else None)
            if current_digest and current_digest != group["sha256"]:
                story.append(_p("Archived capture. The source register lists a newer document version.", "small"))
            for j, term in enumerate(group["terms"], 1):
                key, term_code = f"{prefix}-t{j}", f"{code}.T{j}"
                head = Paragraph(f'<a name="{key}"/>{_markup(term["label"])} · {term_code}', STYLES["class-label"])
                head.vocabulary_entry = self.index, f"{term['label']} · {term_code}", key
                fact, q = term["passage"]
                details = [_p(term["definition"]), _p(term["id"], "small")]
                for m in term["mappings"]:
                    target = m["canonical_id"]
                    anchor = self.definitions.get(target)
                    target_label = self.topic["nodes"][target]["label"]
                    text = _internal(anchor, target_label) if anchor else _markup(target_label)
                    rationale = "<br/>" + _markup(m["rationale"]) if m.get("rationale") else ""
                    details.append(Paragraph(f'{_markup(m["match"])} · {text}{rationale}', STYLES["small"]))
                if not term["mappings"]:
                    details.append(_p("Unmapped source term", "small"))
                refs = [_internal(f"{prefix}-p{fact}-q{q}", f"Passage {code}.P{fact}.{q}")]
                refs.extend(_internal(f"{prefix}-e{n}", f"Edge {code}.R{n}") for n in term["edges"])
                details.append(Paragraph(" · ".join(refs), STYLES["small"]))
                story.append(KeepTogether([head, *details]))
                for obs in term.get("observations", []):
                    if obs["subject_id"] not in self.specimens:
                        continue
                    subject = self.specimens[obs["subject_id"]]
                    state = obs["state"].capitalize()
                    term_link = _internal(key, f"Source term {term_code}")
                    caption = f"Specimen observation · {_markup(subject)} · {_markup(state)} · {term_link}"
                    block = [Paragraph(caption, STYLES["class-label"]), _p(obs["qualifier"], "small")]
                    if obs["passage"]:
                        k, q = obs["passage"]
                        label = f"Observation evidence {code}.P{k}.{q} · {obs['locator']}"
                        block.append(Paragraph(_internal(f"{prefix}-p{k}-q{q}", label), STYLES["small"]))
                    else:
                        verified = obs["citation_status"] in {"current", "historical_verified"}
                        label = "Quoted text" if verified else "Stored quotation · verification unavailable"
                        block.append(_p(f"{obs['locator']} · {label} · “{obs['quote']}”", "cite"))
                    story.append(KeepTogether(block))
            for n, e in enumerate(group["edges"], 1):
                k, q = e["passage"]
                heading = _markup(f"{e['subject']} → {e['predicate']} → {e['object']}")
                block = [Paragraph(f'<a name="{prefix}-e{n}"/>{code}.R{n} · {heading}', STYLES["class-label"])]
                if e["ambiguous_labels"]:
                    block.append(_p(f"Subject ID · {e['from_id']}     Object ID · {e['to_id']}", "small"))
                block.append(Paragraph(_internal(f"{prefix}-p{k}-q{q}", f"Passage {code}.P{k}.{q} · {e['locator']}"), STYLES["small"]))
                story.append(KeepTogether(block))
            for p in group["passages"]:
                k = p["num"]
                head = Paragraph(f'<a name="{prefix}-p{k}"/>{code}.P{k} · {_markup(p["locator"])}', STYLES["class-label"])
                proof = [head]
                for q, (quote, status) in enumerate(p["quotes"].items(), 1):
                    anchor = f'<a name="{prefix}-p{k}-q{q}"/>'
                    if not quote:
                        proof.append(Paragraph(anchor + "Citation text unavailable.", STYLES["small"]))
                        continue
                    caption = "Quoted text" if status in {"current","historical_verified"} else "Stored quotation · verification unavailable"
                    proof.append(Paragraph(anchor + _markup(f"{code}.P{k}.{q} · {caption} · “{quote}”"), STYLES["cite"]))
                if p.get("text") and p["text"] not in p["quotes"]:
                    proof.append(_p(f"Captured paragraph · {p['text']}", "small"))
                story.append(KeepTogether(proof))
        _section(story, "Source vocabulary index", self.prefix + "-index", note)
        story.append(self.index)



def _group_assertion_readings(cases):
    groups = {}
    for case in cases:
        key = (case["from_id"], case["predicate"], case["to_id"], case["interpretation"])
        groups.setdefault(key, []).append(case["witness"])
    return groups


class _ReaderDefinitions:
    def __init__(self, bundle, topic, sources):
        self.bundle = bundle
        self.examples = DefinitionExamples(bundle, topic)
        self.sources = sources
        self.nodes = topic["nodes"]
        self.connections = Connections(bundle, topic, self.examples)

    def citation(self, ref):
        sid = ref["source_id"]
        if sid in self.sources:
            number, item = self.sources[sid]
            value = _internal(f"src-{number}", f"Source {number:02d}")
            current = (item.get("document") or {}).get("sha256")
            if current and current != ref["sha256"]:
                value += " · Archived text " + _markup(ref["sha256"][:12])
        else:
            value = _markup(sid)
        return value + " · " + _markup(ref["locator"])

    def illustration(self, example):
        if not example:
            return []
        label = "Related example" if example.get("related") else "Example"
        if example.get("related"):
            label += " · " + example["label"]
        content = _markup(example["text"])
        if example["verbatim"]:
            content = f"“{content}”"
        return [_reader_field(label, f'{content} &nbsp; {self.citation(example)}')]

    def _connection(self, key, focus=None, anchors=None):
        a, _, z = key
        subject, obj = self.nodes[a], self.nodes[z]
        template, witness = self.connections.rows[key]
        tags = {"{subject}": subject, "{object}": obj}
        reading = []
        for chunk in sentence_parts(template, subject["label"], obj["label"]):
            if chunk not in tags:
                reading.append(_markup(chunk))
                continue
            node = tags[chunk]
            label = node["label"]
            if label and label[1:2].islower():
                label = label[0].lower() + label[1:]
            reading.append(_markup(label) if node["id"] == focus else _internal(node["anchor"], label))
        anchor = (anchors or {}).get(key)
        if anchor and focus == a:
            reading.insert(0, f'<a name="{anchor}"/>')
        tag = _topic_tag(self.bundle, "relation", "/".join(key))
        return "".join(reading) + tag + " &nbsp; " + self.citation(witness)

    def category_example(self, category):
        question = self.examples.category_question(category)
        focus = [_p(question)] if question else []
        readings = [self._connection(k) for k in self.connections.category(category)]
        if readings:
            focus.append(_reader_field("Connections", "<br/>".join(readings)))
        else:
            focus.append(_reader_field("Connections", "The topic has no cited relationship for this category."))
        return focus + self.illustration(self.examples.category_example(category))

    def editorial_links(self, item, citations):
        key = self.connections.editorial(item, citations)
        if key is None:
            return []
        references = self.connections.adjacent(key)
        if not references:
            return []
        return [_reader_field("Connections", self._connection(references[0]))]

    def definition(self, node):
        description = self.examples.descriptions.get(node["id"])
        if description:
            text, witness = description
            return Paragraph(f'{_markup(text)} &nbsp; {self.citation(witness)}', STYLES["body"])
        return _p(node["definition"])

    def concept(self, key, evidence_anchors):
        entries = []
        keys = self.connections.adjacent(key)
        if keys:
            for pos, edge in enumerate(keys):
                reading = self._connection(edge, key, evidence_anchors)
                if pos:
                    entries.append(Paragraph(reading, STYLES["body"]))
                else:
                    entries.append(_reader_field("Connections", reading))
        else:
            entries.append(_reader_field("Connections", "No direct relationship is established in this topic."))
        entries.extend(self.illustration(self.examples.example(key)))
        for boundary in self.examples.distinctions[key][:1]:
            entries.append(Paragraph(
                f'<b>{_markup(boundary["label"])}</b> · {_markup(boundary["text"])} &nbsp; {self.citation(boundary)}',
                STYLES["small"],
            ))
        return entries


def _alignment_report(story, bundle, topic, sources, width, index, evidence_anchors, include_specimens, directory):
    model = bundle["model"]
    concepts = {c["id"]: c for c in model["concepts"]}
    nodes = topic["nodes"]
    anchors = {key: node["anchor"] for key, node in nodes.items()}
    local = {(s["source_id"], c["id"]): c for s in bundle["sources"] for c in s["concepts"]}
    source_digests = {s["source_id"]: s.get("sha256") for s in bundle["sources"]}
    witnesses = source_relation_witnesses(bundle)
    mappings = defaultdict(list)
    for mapping in model["mappings"]:
        mappings[mapping["canonical_id"]].append(mapping)
    patterns = {p["id"]: p for p in bundle["patterns"]}
    edges = sorted(
        model["relations"],
        key=lambda e: (
            -len({a["source_id"] for a in e["evidence"]}),
            e["from_id"],
            e["predicate"],
            e["to_id"],
        ),
    )

    def term(key):
        return Paragraph(
            f'<a href="#{anchors[key]}" color="{BRAND}">{_markup(concepts[key]["label"])}</a>',
            STYLES["class-label"],
        )

    def citation(source_id):
        if source_id in sources:
            n = sources[source_id][0]
            return f'<a href="#src-{n}" color="{BRAND}">Source {n:02d}</a>'
        return _markup(source_id)

    def relationship_citations(edge):
        references = []
        same_passage = {}
        for ref in sorted(edge["evidence"], key=lambda ref: (ref["source_id"], relation_key(ref))):
            sid = ref["source_id"]
            witness = witnesses.get((sid, *relation_key(ref)))
            link = citation(sid)
            if witness:
                link += " · " + _markup(witness["locator"])
                item = sources[sid][1] if sid in sources else {}
                current_hash = (item.get("document") or {}).get("sha256")
                if current_hash and current_hash != witness["sha256"]:
                    link += " · Archived text " + _markup(witness["sha256"][:12])
                pin = _passage_key(witness["sha256"], witness)
                if pin:
                    first = same_passage.setdefault((pin, relation_key(ref)), sid)
                    if first != sid:
                        link += " · Same captured passage as " + citation(first)
            if link not in references:
                references.append(link)
        return "<br/>".join(references)

    def alignment_examples(decisions):
        grouped = {}
        for m in decisions:
            sid = m["source_id"]
            native = local[sid, m["local_id"]]
            pin = _passage_key(source_digests[sid], native)
            key = (pin or sid, m["local_id"], native["label"], native["definition"], m["match"], m["rationale"])
            grouped.setdefault(key, []).append(m)
        groups = list(grouped.values())
        if len(groups) < 2:
            return groups
        alternative = next((g for g in groups[1:] if g[0]["match"] != groups[0][0]["match"]), groups[1])
        return [groups[0], alternative]

    if include_specimens:
        _section(story, "Concept definitions and alignments", f"topic-{index}-definitions", model["title"])
    else:
        _glossary_section(story, "Ontology concepts", f"topic-{index}-definitions", model["title"])
    reader = None if include_specimens else _ReaderDefinitions(bundle, topic, sources)
    if include_specimens and topic["subjects"]:
        story.append(
            _p(
                "Subject labels reflect cited observations. An unlisted subject has no recorded evidence for that concept.",
                "deck",
            )
        )
    categories = list(topic["categories"])
    if include_specimens and topic["instance_records"]:
        categories.append(
            {
                "label": "Specimen vocabulary and scoped observations",
                "nodes": topic["instance_records"],
                "scoped": True,
            }
        )
    for category in categories:
        if category.get("scoped"):
            _section(story, category["label"], f"topic-{index}-specimen-terms", model["title"])
        for position, node in enumerate(category["nodes"]):
            key = node["id"]
            c = concepts[key]
            pattern = patterns[key]
            heading = Paragraph(f'<a name="{anchors[key]}"/>{_markup(c["label"])}'
                                + _topic_tag(bundle, "concept", key), STYLES["title"])
            content = (
                [_p(category["label"], "section" if include_specimens else "class-label")]
                if position == 0 and not category.get("scoped") else []
            )
            content.extend([heading, _p(c["definition"]) if include_specimens else reader.definition(c)])
            if not include_specimens:
                parts = reader.concept(key, evidence_anchors)
                # A well-connected concept may span pages. Keep the definition
                # with its first relationship and let additional readings wrap.
                story.append(KeepTogether(content + parts[:1]))
                story.extend(parts[1:])
                continue
            if include_specimens and node["subjects"]:
                for state, (label, _, ink) in STATES.items():
                    subject_names = [
                        _markup(s["label"])
                        for s in topic["subjects"]
                        if node["subjects"].get(s["id"]) == state
                    ]
                    if subject_names:
                        content.append(
                            Paragraph(
                                f'<font name="{BOLD}" color="{ink}">{label}</font> &nbsp; {" · ".join(subject_names)}',
                                STYLES["small"],
                            )
                        )
                for observation in node["observations"]:
                    if node is not topic["evidence_example"] and observation["state"] in {
                        "absent",
                        "conditional",
                    }:
                        content.append(
                            Paragraph(
                                f"{citation(observation['source_id'])} · {_markup(observation['qualifier'])}",
                                STYLES["cite"],
                            )
                        )
            elif include_specimens and topic["subjects"]:
                content.append(_p("Unknown for all subjects.", "small"))
            if not bundle.get("partial_approval"):
                content.append(_p(f"{pattern['category'].capitalize()} · {pattern['mapping_count']} source-term alignments",
                                  "small"))
            decisions = sorted(
                mappings[key],
                key=lambda m: (m["match"] not in {"exact", "equivalent"}, m["source_id"], m["local_id"]),
            )
            for matches in alignment_examples(decisions) if not bundle.get("partial_approval") else ():
                m = matches[0]
                native = local[m["source_id"], m["local_id"]]
                assignments = " · ".join(citation(row["source_id"]) for row in matches)
                if len(matches) > 1:
                    assignments += " · Same captured passage"
                content.append(
                    Paragraph(
                        f"{_markup(native['label'])} · {_markup(m['match'])} · {assignments}"
                        f"<br/>{_markup(m['rationale'])}",
                        STYLES["cite"],
                    )
                )
            if key in directory.by_concept:
                content.append(Paragraph("Source vocabulary · " + " · ".join(directory.by_concept[key]), STYLES["small"]))
            story.append(KeepTogether(content))
            if include_specimens and node is topic["evidence_example"]:
                _evidence_notes(story, topic, index, sources)

    if not include_specimens:
        return
    cards = {c["predicate"]: c for c in (model.get("predicate_registry") or {}).get("definitions", [])}

    def relationship_table(title, key, records, note="Read each row from subject through predicate to object. Source numbers link to the register. The locator identifies the passage in the captured text."):
        _section(
            story,
            title,
            key,
            note,
        )
        rows = [[_p(h, "eyebrow") for h in ("Concept", "Relationship", "Target", "Evidence")]]
        for e in records:
            anchor = evidence_anchors.get((e["from_id"], e["predicate"], e["to_id"]))
            bookmark = f'<a name="{anchor}"/>' if anchor else ""
            predicate = _markup(e["predicate"].replace("-", " ").replace("_", " "))
            if e["predicate"] in cards:
                predicate = f'<a href="#topic-{index}-reading-{e["predicate"]}" color="{BRAND}">{predicate}</a>'
            rows.append(
                [
                    term(e["from_id"]),
                    Paragraph(
                        bookmark + predicate + _topic_tag(bundle, "relation", "/".join(relation_key(e))),
                        STYLES["small"],
                    ),
                    term(e["to_id"]),
                    Paragraph(
                        relationship_citations(e),
                        STYLES["small"],
                    ),
                ]
            )
        story.append(
            _CitationTable(
                rows,
                colWidths=[width * f for f in (0.27, 0.19, 0.27, 0.27)],
                repeatRows=1,
                style=TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(PALE)]),
                    ]
                ),
            )
        )

    if topic["schema_reviewed"]:
        reusable, editorial, scoped = [], [], []
        for edge in edges:
            key = (edge["from_id"], edge["predicate"], edge["to_id"])
            if key in evidence_anchors:
                reusable.append(edge)
            elif key in topic["schema_edge_keys"]:
                editorial.append(edge)
            else:
                scoped.append(edge)
        if reusable:
            relationship_table("Schema relationships", f"topic-{index}-relations", reusable)
        if cards:
            _section(story, "Reading the arrows", f"topic-{index}-readings",
                     "Each interpretation below names the assertion and source passage it covers.")
            for predicate, card in sorted(cards.items()):
                heading = f'<a name="topic-{index}-reading-{predicate}"/>{_markup(card["label"])}'
                story.append(KeepTogether([
                    Paragraph(heading, STYLES["title"]),
                    _p(card["definition"]),
                    _p("Forward reading · " + card["forward_reading"], "small"),
                    _p("Reverse reading · " + card["reverse_reading"], "small"),
                    _p(card["scope"], "small"),
                ]))
                for field, caption in (("examples", "Reviewed assertion"), ("counterexamples", "Contrast")):
                    for (from_id, verb, to_id, interpretation), case_witnesses in _group_assertion_readings(card[field]).items():
                        triple = " → ".join((concepts[from_id]["label"], verb.replace("-", " "),
                                             concepts[to_id]["label"]))
                        for i, witness in enumerate(case_witnesses):
                            body = [] if i else [_p(f"{caption} · {triple}", "class-label"), _p(interpretation)]
                            provenance = citation(witness["source_id"]) + " · " + _markup(witness["locator"])
                            body.extend([_p(witness["quote"], "cite"), Paragraph(provenance, STYLES["small"])])
                            story.append(KeepTogether(body))
        if scoped and include_specimens:
            relationship_table("Specimen and scoped relationships", f"topic-{index}-scoped-relations", scoped)
        if editorial:
            relationship_table(
                "Additional editorial relationships", f"topic-{index}-editorial-relations", editorial,
                "Stored assertions outside the published graph. The evidence column lists their recorded source references.",
            )
    elif edges:
        relationship_table("Canonical relationships", f"topic-{index}-relations", edges)


def _outline_node(label, anchor):
    return {"label": label, "anchor": anchor}


def _tree_branches(roots, anchors, *, preview=False):
    def node(item):
        return _outline_node(item["label"], anchors[item["id"]])

    return [(node(p), [node(c) for c in (p["children"][:2] if preview else p["children"])]) for p in roots]


def _complete_tree(story, title, roots, anchors, headings):
    story.extend(structure_diagrams(title, _tree_branches(roots, anchors), headings=headings))
    # Deeper charts start at their actual parent. A grandchild never becomes a child of the domain.
    stack = list(reversed(roots))
    while stack:
        parent = stack.pop()
        children = [c for c in parent["children"] if c["children"]]
        if children:
            story.extend(
                structure_diagrams(
                    _outline_node(parent["label"], anchors[parent["id"]]),
                    _tree_branches(children, anchors),
                    headings=("Parent", "Child", "Member"),
                )
            )
            stack.extend(reversed(children))


def _schema_term_index(story, topic, width):
    nodes = sorted(
        (topic["nodes"][key] for key in topic["schema_node_ids"]),
        key=lambda node: (node["label"].casefold(), node["id"]),
    )
    _section(story, "Schema term index", topic["anchor"] + "-term-index", topic["label"])
    story.append(
        _p(
            f"{len(nodes)} reusable terms in alphabetical order across each row. "
            "Select a term to open its definition and cited evidence.",
            "deck",
        )
    )
    cells = [
        Paragraph(f'<a href="#{node["anchor"]}" color="{BRAND}">{_markup(node["label"])}</a>', STYLES["body"])
        for node in nodes
    ]
    columns = 3
    # Pad the last row, so its terms keep the same reading order and footprint.
    cells.extend([""] * (-len(cells) % columns))
    story.append(
        Table(
            [cells[start : start + columns] for start in range(0, len(cells), columns)],
            colWidths=[width / columns] * columns,
            splitInRow=1,
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, colors.HexColor(PALE)]),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            ),
        )
    )


def _evidence_notes(story, topic, index, sources):
    node = topic["evidence_example"]
    _section(story, "Evidence notes", f"topic-{index}-notes", node["label"])
    for subject in topic["subjects"]:
        rows = [o for o in node["observations"] if o["subject_id"] == subject["id"]]
        if not rows:
            continue
        for ordinal, row in enumerate(rows):
            ref = sources.get(row["source_id"])
            citation = (
                f'<a href="#src-{ref[0]}" color="{BRAND}">Source {ref[0]:02d}</a>'
                if ref
                else _markup(row["source_id"])
            )
            story.append(
                KeepTogether(
                    [
                        *([_p(subject["label"], "title")] if ordinal == 0 else []),
                        _p(" · ".join(filter(None, (row["state"].capitalize(), row["qualifier"])))),
                        Paragraph(
                            f"{citation} · {_markup(row['locator'])} &nbsp; “{_markup(row['quote'])}”",
                            STYLES["cite"],
                        ),
                    ]
                )
            )


def _specimen_validation(story, study, topic, index, sources, width, *, detailed):
    checks = validate_specimens(study, study["model"]["specimen_cases"])
    coverage, counts = checks["coverage"], checks["counts"]
    subjects = {subject["id"]: subject["label"] for subject in study["subjects"]}
    pinned = {doc["source_id"]: doc for doc in study["sources"]}
    _section(story, "Specimen validation", f"topic-{index}-specimens", topic["label"])
    if study.get("analysis_approval") == "pending":
        story.append(_p("Specimen analysis pending approval", "eyebrow"))
    story.append(
        _p(
            f"{counts['pass']} passed · {counts['fail']} failed · {counts['unresolved']} unresolved",
            "title",
        )
    )
    story.append(
        _p(
            f"{coverage['subjects_tested']} of {coverage['subjects_total']} specimens and "
            f"{coverage['concepts_tested']} of {coverage['concepts_total']} concepts tested at analysis "
            f"revision {study['analysis_revision']}. Unknown means no matching observation in the selected scope.",
            "deck",
        )
    )
    if not detailed:
        from .domain_report_validation import draw_specimen_comparison

        draw_specimen_comparison(story, study, checks, sources)
        story.append(_p("Open Specimen checks in the domain workspace to inspect each case, its scope and its evidence.", "small"))
        return

    def source_label(key, locator=None):
        number = sources.get(key)
        label = f"Source {number[0]:02d}" if number else pinned.get(key, {}).get("title", key)
        return _link(pinned.get(key, {}).get("url"), " · ".join(filter(None, (label, locator))))

    table = [
        [
            _p(label, "eyebrow")
            for label in ("Specimen and concept", "Expected", "Observed", "Scope and source")
        ]
    ]
    for row in checks["rows"]:
        concept = topic["nodes"].get(row["concept_id"])
        name = (
            f'<a href="#{concept["anchor"]}" color="{BRAND}">{_markup(concept["label"])}</a>'
            if concept
            else _markup(row["concept_id"])
        )
        evidence = []
        for obs in row["evidence"]:
            link = source_label(obs["source_id"], obs["locator"])
            evidence.append(" · ".join(filter(None, (_markup(obs["qualifier"]), link))))
        if not evidence:
            scope = row.get("scope", {})
            evidence.append(_markup(row.get("reason") or "No matching observation."))
            if scope.get("qualifier"):
                evidence.append(_markup(scope["qualifier"]))
            if scope.get("source_id"):
                evidence.append(source_label(scope["source_id"]))
        table.append(
            [
                Paragraph(
                    f"{_markup(subjects.get(row['subject_id'], row['subject_id']))}<br/>{name}",
                    STYLES["definition"],
                ),
                _p(row["expected"].capitalize(), "small"),
                _p((row["actual"] or "unresolved").capitalize(), "small"),
                Paragraph("<br/>".join(dict.fromkeys(evidence)), STYLES["small"]),
            ]
        )
    story.append(
        Table(
            table,
            colWidths=[width * f for f in (0.28, 0.14, 0.14, 0.44)],
            repeatRows=1,
            splitInRow=1,
            style=TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(PALE)]),
                ]
            ),
        )
    )


def _reader_classifications(story, tree, records, sources, anchors):
    """Print each classification criterion immediately before its reviewed values."""
    by_id = {r["id"]: r for r in records}
    pending = [(node, None) for node in reversed(tree)]
    if not pending:
        return
    _glossary_section(story, "Taxonomy definitions", "taxonomy-records")
    while pending:
        node, parent = pending.pop()
        key = node["id"]
        pending.extend((child, node) for child in reversed(node["children"]))
        item = by_id[key]
        connections = []
        if parent:
            broader = _internal(anchors[parent["id"]], parent["label"])
            connections.append(f"This is a narrower classification within {broader}.")
        if node["children"]:
            values = [_internal(anchors[child["id"]], child["label"]) for child in node["children"]]
            connections.append("Its narrower classifications include " + ", ".join(values) + ".")
        relations = [_reader_field("Connections", " ".join(connections))] if connections else []
        story.append(_record(item, sources, anchor=anchors[key], reader_connections=relations))


def export_report(store, domain_id, expected_revision=None, *, format="pdf", approval_filter=None,
                  google_table=None, google_location=None):
    """Produce a domain download from a single revision-pinned snapshot."""
    if format == "glossary_zip":
        from .domain_glossary_export import build_glossary_archive

        if approval_filter is not None:
            raise ValueError("The approval filter applies to PDF editions. The glossary ZIP exports captured evidence.")
        revision, data = build_glossary_archive(store, domain_id, expected_revision)
        suffix, media_type = "glossary.zip", "application/zip"
        edition = {"content_scope": "evidence_archive", "approval_filtered": False}
    elif format in {"pdf", "pdf_with_specimens"}:
        approval_filter = "approved" if approval_filter is None else approval_filter
        snapshot = report_snapshot(store, domain_id, expected_revision)
        detailed = format == "pdf_with_specimens"
        revision = snapshot["domain"]["revision"]
        data = build_domain_report(snapshot, include_specimens=detailed, approval_filter=approval_filter,
                                   google_table=google_table, google_location=google_location)
        suffix, media_type = ("specimen-review.pdf" if detailed else "report.pdf"), "application/pdf"
        if approval_filter == "pending_changes":
            suffix = suffix.removesuffix(".pdf") + "-pending-changes.pdf"
        elif approval_filter == "all":
            suffix = suffix.removesuffix(".pdf") + "-including-pending.pdf"
        edition = {"approval_filter": approval_filter, "approval_filtered": approval_filter != "all",
                   "context_review": snapshot["content_review"]["context"],
                   "pending_definitions": snapshot["content_review"]["definitions"]["pending"]}
        if approval_filter == "pending_changes":
            edition["changes"] = snapshot["approval_delta"]["counts"]
            edition["baseline_revision"] = snapshot["approval_delta"]["baseline_revision"]
    else:
        raise ValueError("Choose pdf, pdf_with_specimens or glossary_zip as the domain report format.")
    return data, {
        "domain_id": domain_id, "revision": revision, "filename": f"{domain_id}-r{revision}-{suffix}",
        "content_type": media_type, "size_bytes": len(data), **edition,
    }


def _empty_inventory_message(review, approval_filter):
    pending = review.get("counts", {}).get("pending", 0)
    if pending:
        if approval_filter == "all":
            if pending == review.get("change_counts", {}).get("deleted"):
                return (f"The current draft is empty after {_count_label(pending, 'proposed removal')}. "
                        "The changes-only report lists the previous entries.")
            return f"This edition has no current entries to display. {_count_label(pending, 'entry', 'entries')} awaiting review."
        return f"This edition has no approved records. Awaiting review: {pending}."
    return "This revision has no records."


def _domain_context(story, domain, groups, topics, models, sources, anchors, review, context_state, report_source, empty_message):
    heading = _p("Domain context", "hero")
    heading.section_key = "section-context"
    story.append(heading)
    story.append(report_source)
    tallies = [review["definitions"], review["context"], review.get("by_kind", {}).get("source", {})]
    rows = [[_p(label, "class-label") for label in
             ("Review status", "Definitions", f"Context · {context_state}", "Sources")]]
    for status in ("approved", "pending"):
        row = [_p(status.capitalize(), "definition")]
        for counts in tallies:
            count = counts.get(status, 0)
            color = BRAND if status == "pending" and count else INK
            row.append(Paragraph(f'<font name="{BOLD}" color="{color}">{count}</font>', STYLES["definition"]))
        rows.append(row)
    width = PAGE_W - 2 * LEFT - 12
    story.append(Table(rows, colWidths=[width * f for f in (.24, .22, .36, .18)], hAlign="LEFT",
                       style=TableStyle([
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(PALE)),
                           ("LINEBELOW", (0, 0), (-1, 0), .6, colors.HexColor(RULE)),
                           ("LINEBELOW", (0, -1), (-1, -1), .6, colors.HexColor(RULE)),
                           ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                       ])))
    story.append(Spacer(1, 8))
    description = domain.get("description", "")
    has_description = bool(description) and not _comparison_guide(description)
    if has_description:
        story.append(Paragraph(_markup(description) + _approval_tag(domain.get("description_approval")), STYLES["lead"]))
    for row in groups["context"]:
        story.append(_record(row, sources, anchor=anchors["context", row["id"]]))
    for topic in topics:
        story.append(Paragraph(_markup(topic["label"]) + _approval_tag(models[topic["id"]].get("scope_approval")), STYLES["title"]))
        if topic["scope"]:
            story.append(_p(topic["scope"]))
        if not groups["context"]:
            for question in models[topic["id"]]["model"].get("questions", []):
                story.append(_p(question, "small"))
    if not (has_description or groups["context"] or topics):
        message = "A domain description or context has yet to be recorded." if any(groups.values()) else empty_message
        story.append(_p(message, "deck"))
        return False
    return True


def _map_examples(topic, category):
    # Follow the editor's ordering. Include a concrete subtype when its parent
    # is shown so that the reader can see how a more specific term is used.
    nodes = [n for n in category["nodes"] if n["label"] != category["label"]]
    examples = nodes[:4]
    keys = {n["id"] for n in examples}
    children = {c["id"] for p, cs in topic["subtype_branches"] if p["id"] in keys for c in cs}
    extra = next((n for n in nodes[4:] if n["id"] in children), None)
    if extra:
        examples.append(extra)
    return [tuple(examples)] if examples else []


def _taxonomy_map(story, domain, topics, roots, tax, tax_anchors, *, technical):
    _section(story, "Taxonomy map", "taxonomy-map")
    views = None if technical else taxonomy_views(domain["id"], topics, roots)
    if views:
        topic, = topics
        story.append(_p(f"Topic · {topic['label']}", "small"))
        components = views["types"]
        story.append(_p(components["question"], "title"))
        story.extend(structure_diagrams(
            components["label"], topic["subtype_branches"], headings=("Perspective", "Component type", "Direct subtype")
        ))
        operating = views["classifications"]
        story.append(_p(operating["question"], "title"))
        _complete_tree(story, operating["label"], roots, tax_anchors, ("Perspective", "Classification axis", "Value"))
        return
    for topic in topics:
        if topic["subtype_branches"]:
            story.append(_p("Broader types and direct subtypes", "title"))
            story.append(_p(
                "Each subtype has a reviewed is-a relationship to the broader type on its left. "
                "A subtype can appear under more than one broader type.", "small"
            ))
            story.extend(structure_diagrams(
                topic["label"], topic["subtype_branches"], headings=("Topic", "Broader type", "Direct subtype")
            ))
    if roots:
        if any(t["schema_reviewed"] for t in topics):
            story.append(_p("Catalog classifications" if technical else "Classification axes and values", "title"))
            if technical:
                profiles = sum(item.get("subtype") == "Product profile" for item in tax)
                if profiles:
                    story.append(Paragraph(
                        f'<a href="#section-profiles" color="{BRAND}">View the {profiles} product '
                        f"{'profile' if profiles == 1 else 'profiles'}.</a>", STYLES["small"]
                    ))
        _complete_tree(story, domain["title"], roots, tax_anchors, ("Domain", "Classification", "Member"))


def build_domain_report(snapshot: dict, *, include_specimens=False, approval_filter="approved",
                        google_table=None, google_location=None) -> bytes:
    """Serialize one already-read snapshot. All diagrams use only local, explicitly stored edges."""
    if approval_filter == "pending_changes":
        from .domain_report_delta import build_change_report

        return build_change_report(snapshot, detailed=include_specimens, google_table=google_table,
                                   google_location=google_location)
    if approval_filter not in {"approved", "all"}:
        raise ValueError("Choose approved, all or pending_changes as the PDF approval filter.")
    snapshot, approval = project_edition(snapshot, approval_filter)
    domain = snapshot["domain"]
    domain_id = domain["id"]
    _register_fonts()
    groups, has_comparisons = _report_groups(snapshot)
    sources = {r["id"]: (n, r) for n, r in enumerate(groups["source"], start=1)}
    record_anchors = {
        (kind, item["id"]): f"record-{kind}-{n}"
        for kind in ("glossary", "evaluation", "context", "operator")
        for n, item in enumerate(groups[kind])
    }
    operators = {item["id"]: item["title"] for item in groups["operator"]}
    revision = domain["revision"]
    stream = BytesIO()
    report_label = "Specimen review" if include_specimens else "Domain report"
    running_title = report_label
    if not include_specimens:
        suffix = " · " + report_label
        name_width = 285 - pdfmetrics.stringWidth(suffix, FONT, 8)
        running_title = _short(domain["title"], name_width, FONT, 8) + suffix
    context = approval["context"]
    context_state = {"empty": "Empty", "pending": "Pending", "approved": "Approved"}[context["status"]]
    if context["approved"] and context["pending"]:
        context_state = "Partially approved"
    edition_label = "Approved only" if approval_filter == "approved" else "Includes pending"
    footer = (f"{edition_label}    ·    Context: {context_state} ({context['approved']} approved, {context['pending']} pending)"
              f"    ·    Pending definitions: {approval['definitions']['pending']}")
    report = _Report(
        stream,
        pagesize=A4,
        leftMargin=LEFT,
        rightMargin=LEFT,
        topMargin=52,
        bottomMargin=47,
        title=f"{domain['title']} | Knowledge Catalog {report_label.lower()}",
        author="Knowledge Catalog",
        subject=google_table,
        invariant=True,
        lang="en",
    )

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(BRAND)
        canvas.rect(LEFT, PAGE_H - 32, 12, 3, fill=1, stroke=0)
        canvas.setFont(BOLD, 8)
        canvas.setFillColor(INK)
        canvas.drawString(LEFT + 18, PAGE_H - 33, "GOOGLE KNOWLEDGE CATALOG" if google_table else "KNOWLEDGE CATALOG")
        canvas.setFillColor(MUTED)
        canvas.setFont(FONT, 8)
        canvas.drawRightString(PAGE_W - LEFT, PAGE_H - 33, running_title)
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.5)
        canvas.line(LEFT, 42, PAGE_W - LEFT, 42)
        canvas.setFillColor(INK)
        canvas.drawString(LEFT, 30, footer)
        canvas.setFillColor(MUTED)
        canvas.drawString(LEFT, 16, _short(f"{domain_id}   /   Revision {revision}", 340, FONT, 8))
        canvas.drawRightString(PAGE_W - LEFT, 16, f"Page {doc.page}")
        canvas.restoreState()

    state = _text(domain.get("status")).capitalize()
    story = [_p(f"{domain['title']}   /   REVISION {revision}   /   EDITORIAL STATE · {state.upper()}", "eyebrow")]
    report_source = _report_source(google_table, google_location)
    if include_specimens:
        story.append(report_source)
    ont, tax = groups["ontology"], groups["taxonomy"]
    catalog_graph = _catalog_graph(ont, sources, snapshot.get("catalog_class_witnesses", {}))
    visible_ids = {n["id"] for n in catalog_graph["nodes"]}
    linked_children = {e["from_id"] for e in catalog_graph["edges"]}
    visible_classes = [
        row if row["id"] in linked_children else {**row, "evidence": {}}
        for row in ont if row["id"] in visible_ids
    ]
    class_anchors = {item["id"]: f"class-{n}" for n, item in enumerate(ont)}
    tax_anchors = {item["id"]: f"tax-{n}" for n, item in enumerate(tax)}
    models = snapshot.get("ontology_models") or {}
    for key, bundle in models.items():
        if bundle["domain_id"] != domain_id or bundle["topic_id"] != key:
            raise ValueError("The ontology belongs to a different domain or topic.")
    taxonomy_for_map = tax if include_specimens else [row for row in tax if row.get("subtype") != "Product profile"]
    hierarchy_model = build_report_hierarchy(snapshot, {**groups, "ontology": visible_classes, "taxonomy": taxonomy_for_map})
    topics = hierarchy_model["topics"]
    directories = []
    for i, topic in enumerate(topics):
        bundle = models[topic["id"]]
        data = snapshot.get("source_vocabularies", {}).get(topic["id"])
        if data is None:
            data = source_vocabulary(bundle)
        source_versions = {s["source_id"]: s.get("sha256") for s in bundle["sources"]}
        if (data["domain_id"], data["topic_id"], data["analysis_revision"]) != (
            domain_id, topic["id"], bundle.get("analysis_revision"),
        ) or any(g["source_id"] not in source_versions or source_versions[g["source_id"]] != g["sha256"]
                 for g in data["groups"]):
            raise ValueError("The source vocabulary belongs to a different domain, topic, revision or document version.")
        directories.append(_VocabularyDirectory(data, topic, i, sources, include_specimens, len(topics) > 1))
    reviewed_topics = any(topic["schema_reviewed"] for topic in topics)
    atlases = [
        _ReportAtlas(
            project_graph(models[topic["id"]], include_evidence=False),
            {node["id"]: node["anchor"] for c in topic["categories"] for node in c["nodes"]},
            f"topic-{index}",
            {key: node.get("definition") for key, node in topic["nodes"].items()},
            schema=topic["schema_reviewed"],
        )
        for index, topic in enumerate(topics)
    ]
    if not topics and ont:
        atlases.append(_ReportAtlas(catalog_graph, class_anchors, "classes",
                                    {item["id"]: item.get("description") for item in ont}, catalog=True))
    for topic, atlas in zip(topics, atlases):
        topic["schema_node_ids"] = set(atlas.nodes)
        topic["visible_categories"] = [
            {**category, "nodes": members} for category in topic["categories"]
            if (members := [node for node in category["nodes"] if node["id"] in atlas.nodes])
        ]
        subtype_ids = {(e["from_id"], e["to_id"]) for e in atlas.edges.values() if e["predicate"] in {"is-a", "is_a"}}
        topic["subtype_branches"] = [
            (parent, supported)
            for parent, children in topic["subtype_branches"]
            if (supported := [c for c in children if (c["id"], parent["id"]) in subtype_ids])
        ]
    populated_atlases = [atlas for atlas in atlases if atlas.panels]
    # Put the reviewed ontology immediately after context in both editions.
    opening = next((atlas for atlas in populated_atlases if atlas.schema or atlas.catalog), None)
    empty_message = _empty_inventory_message(approval, approval_filter)
    has_context = _domain_context(story, domain, groups, topics, models, sources, record_anchors, approval,
                                  context_state, report_source, empty_message)
    if not include_specimens and any(models[t["id"]]["model"].get("questions") for t in topics):
        story.append(Paragraph(_internal("section-validation-context", "Read the evidence behind the validation questions"),
                               STYLES["small"]))
    if opening or (has_context and (any(groups.values()) or topics)):
        story.append(PageBreak())
    if opening:
        opening.draw(story, opening.panels[0], opening=True, directories=include_specimens)
        story.append(PageBreak())
    headings = ("Domain", "Category", "Concept")
    if len(topics) == 1:
        if topics[0]["schema_reviewed"]:
            headings = ("Domain", "Report group", "Concept")
        if include_specimens:
            branches = [
                (c, [node for node in c["nodes"] if node["label"] != c["label"]][:2])
                for c in topics[0]["visible_categories"]
            ]
        else:
            branches = [(c, _map_examples(topics[0], c)) for c in topics[0]["visible_categories"]]
            headings = ("Domain", "Area", "Concept examples")
    elif topics:
        branches = [
            (t, t["visible_categories"][:2]) for t in topics if t["visible_categories"]
        ]
        headings = ("Domain", "Topic", "Category")
    elif visible_classes:
        branches = _tree_branches(hierarchy_model["classes"], class_anchors, preview=True)
        headings = ("Domain", "Class", "Subtype")
    else:
        branches = _tree_branches(hierarchy_model["taxonomy"], tax_anchors, preview=True)
        headings = ("Domain", "Classification", "Member")
    if not branches and not topics:
        headings = ("Domain", "Record type", "Example")
        for kind, records in groups.items():
            if records and kind not in {"ontology", "taxonomy"}:
                examples = [
                    _outline_node(
                        item["title"],
                        f"src-{sources[item['id']][0]}"
                        if kind == "source"
                        else record_anchors[kind, item["id"]],
                    )
                    for item in records[:2]
                ]
                branches.append((GROUPS[kind], examples))
    if branches or topics or include_specimens:
        heading = _p("Domain map", "hero")
        heading.section_key = "section-domain-map"
        story.append(heading)
    if branches:
        story.extend(structure_diagrams(domain["title"], branches, headings=headings))
        if topics and include_specimens:
            counts = [
                sum(len(t["visible_categories"]) for t in topics),
                sum(len(a.nodes) for a in atlases),
                sum(len(a.edges) for a in atlases),
            ]
            reviewed = all(t["schema_reviewed"] for t in topics)
            group_count = _count_label(counts[0], "report group") if reviewed else _count_label(
                counts[0], "category", "categories"
            )
            story.append(
                _p(
                    f"{group_count} · {_count_label(counts[1], 'visible concept')} · "
                    f"{_count_label(counts[2], 'sourced relationship')}",
                    "small",
                )
            )
            story.append(_p("Selected branches and examples. Select a label for its definition.", "small"))
        elif visible_classes and include_specimens:
            story.append(
                _p(
                    f"{_count_label(len(visible_classes), 'visible class', 'visible classes')} · "
                    f"{_count_label(len(catalog_graph['edges']), 'sourced relationship')}",
                    "small",
                )
            )
        for atlas in atlases if include_specimens else ():
            if atlas.panels:
                label = "Open ontology schema" if atlas.schema else "Open RDF graph"
                if len(atlases) > 1:
                    label += f" · {atlas.graph['title']}"
                overview = atlas.panels[0]
                shortcuts = [atlas.link(overview["id"], label)]
                gateway = min(
                    (key for key in atlas.graph.get("map_focus", []) if key in overview["portals"]),
                    key=lambda key: atlas.numbers[overview["portals"][key]],
                    default=None,
                )
                if gateway:
                    shortcuts.append(atlas.link(overview["portals"][gateway], atlas.nodes[gateway]["label"]))
                story.append(Paragraph(" &nbsp; · &nbsp; ".join(shortcuts), STYLES["body"]))
        contents = []
        if hierarchy_model["taxonomy"] or any(t["subtype_branches"] for t in topics):
            contents.append(f'<a href="#section-taxonomy-map" color="{BRAND}">Taxonomy map</a>')
        for i, topic in enumerate(topics):
            if topic["schema_reviewed"] and topic["schema_node_ids"]:
                label = "Schema term index" if len(topics) == 1 else f"Schema terms · {topic['label']}"
                contents.append(
                    f'<a href="#section-{topic["anchor"]}-term-index" color="{BRAND}">{_markup(label)}</a>'
                )
            if directories[i].groups:
                label = "Source vocabulary" if len(topics) == 1 else f"Source vocabulary · {topic['label']}"
                contents.append(directories[i].index_link(label))
            if include_specimens and topic["evidence_example"]:
                label = (
                    "Compare subject evidence" if len(topics) == 1 else f"Compare evidence · {topic['label']}"
                )
                contents.append(f'<a href="#section-topic-{i}-evidence" color="{BRAND}">{_markup(label)}</a>')
            if models[topic["id"]]["model"].get("specimen_cases"):
                label = (
                    "Specimen validation" if len(topics) == 1 else f"Specimen validation · {topic['label']}"
                )
                contents.append(
                    f'<a href="#section-topic-{i}-specimens" color="{BRAND}">{_markup(label)}</a>'
                )
        if groups["glossary"] and reviewed_topics:
            contents.append(f'<a href="#section-glossary" color="{BRAND}">Catalog glossary</a>')
        if contents and include_specimens:
            story.append(Paragraph(" &nbsp; · &nbsp; ".join(contents), STYLES["small"]))
    elif topics and not any(a.graph.get("omitted_nodes") for a in atlases):
        story.append(_p("This revision has no reviewed schema concepts.", "deck"))
    for atlas in atlases:
        atlas.draw_omissions(story, technical=include_specimens, multiple_atlases=len(atlases) > 1)
    if branches or topics:
        story.append(PageBreak())
    roots = hierarchy_model["taxonomy"]
    if not include_specimens:
        profile_parents = {
            (r.get("evidence") or {}).get("target_id") for r in tax if r.get("subtype") == "Product profile"
        }
        product_categories = {
            r["id"] for r in tax if r.get("subtype") == "Product category" and r["id"] in profile_parents
        }
        roots = [r for r in roots if r["id"] not in product_categories or r["children"]]
    has_taxonomy = bool(roots or any(t["subtype_branches"] for t in topics))
    if has_taxonomy and not include_specimens:
        _taxonomy_map(story, domain, topics, roots, tax, tax_anchors, technical=False)
        if any(atlas is not opening or len(atlas.panels) > 1 for atlas in populated_atlases):
            story.append(PageBreak())
    drew_atlas_page = False
    for atlas in populated_atlases:
        panels = atlas.panels[1:] if atlas is opening else atlas.panels
        for panel in panels:
            if drew_atlas_page:
                story.append(PageBreak())
            atlas.draw(story, panel, directories=include_specimens)
            drew_atlas_page = True
        if len(atlas.panels) > 1 and include_specimens:
            story.append(PageBreak())
            atlas.draw_index(story)
        if include_specimens:
            atlas.draw_components(story)
    if drew_atlas_page and (not topics or has_taxonomy and include_specimens):
        story.append(PageBreak())
    if has_taxonomy and include_specimens:
        _taxonomy_map(story, domain, topics, roots, tax, tax_anchors, technical=True)
    for i, topic in enumerate(topics):
        if include_specimens and topic["schema_reviewed"] and topic["schema_node_ids"]:
            story.append(PageBreak())
            _schema_term_index(story, topic, report.width - 12)
            if directories[i].groups:
                story.append(Paragraph(directories[i].index_link(), STYLES["small"]))
    for n, topic in enumerate(topics):
        example = topic["evidence_example"]
        if include_specimens and example:
            story.append(PageBreak())
            _section(story, "Evidence by subject", f"topic-{n}-evidence", topic["label"])
            story.append(
                Paragraph(
                    f'<a href="#{example["anchor"]}" color="{INK}">{_markup(example["label"])}</a>',
                    STYLES["section"],
                )
            )
            story.extend(
                evidence_diagrams(
                    [
                        (s["label"], [(example, example["subjects"].get(s["id"], "unknown"))])
                        for s in topic["subjects"]
                    ],
                    shared_concept=True,
                )
            )
            story.append(
                Paragraph(
                    f'<a href="#section-topic-{n}-notes" color="{BRAND}">Read the conditions and cited passages</a>',
                    STYLES["small"],
                )
            )
        if models[topic["id"]].get("corpus_changed"):
            story.append(
                _p(
                    "The source inventory has changed since this analysis. Evidence refers to the cited versions.",
                    "small",
                )
            )
        if include_specimens and models[topic["id"]]["model"].get("specimen_cases"):
            story.append(PageBreak())
            _specimen_validation(story, models[topic["id"]], topic, n, sources, report.width - 12, detailed=True)
    reader_definitions = {}
    if not include_specimens and (topics or roots or ont or groups["glossary"]):
        if topics:
            story.append(PageBreak())
        _section(story, "Glossary", "glossary")
        reader_definitions = {t["id"]: _ReaderDefinitions(models[t["id"]], t, sources) for t in topics}
    if topics:
        if include_specimens:
            story.append(PageBreak())
            _section(story, "Category definitions", "categories")
        else:
            _glossary_section(story, "Categories", "categories")
        for topic in topics:
            story.append(
                Paragraph(f'<a name="{topic["anchor"]}"/>{_markup(topic["label"])}',
                          STYLES["title" if include_specimens else "small"])
            )
            definitions = reader_definitions.get(topic["id"])
            for category in topic["categories"]:
                story.append(
                    KeepTogether(
                        [
                            Paragraph(
                                f'<a name="{category["anchor"]}"/>{_markup(category["label"])}'
                                + _topic_tag(models[topic["id"]], "category", category["id"]),
                                STYLES["title"],
                            ),
                            _p(category["definition"]),
                            *([_p(f"{len(category['nodes'])} concepts", "small")] if include_specimens
                              else definitions.category_example(category)),
                        ]
                    )
                )
    if include_specimens:
        _section(story, "Domain overview", "overview")
        hierarchy = snapshot.get("hierarchy") or {}
        parent = hierarchy.get("parent") or {}
        parent_name = parent.get("title") or domain.get("parent_id") or domain.get("parent_binding")
        binding = domain.get("binding")
        scope = [f"Domain ID: {domain_id}", "Parent: " + (parent_name or "None")]
        if binding:
            scope.append("Google binding: " + binding)
        elif google_table:
            scope.append("Google Knowledge Catalog entry group")
        else:
            scope.append("Workspace only")
        if domain.get("published_revision") and domain["published_revision"] != revision:
            scope.append(f"Last published revision: {domain['published_revision']}")
        story.append(_p("   ·   ".join(scope), "small"))
        story.append(Spacer(1, 6))
        if any(groups.values()):
            story.append(_Inventory(groups, reviewed_topics=reviewed_topics))
        else:
            story.append(_p(empty_message, "lead"))
    for n, topic in enumerate(topics):
        _alignment_report(
            story, models[topic["id"]], topic, sources, report.width - 12, n, atlases[n].evidence_anchors,
            include_specimens, directories[n],
        )
    if ont and include_specimens:
        class_title = (
            "Catalog records from source ontologies"
            if any(t["schema_reviewed"] for t in topics)
            else "Catalog class definitions"
        )
        _section(story, class_title if topics else "Class definitions", "ontology-records")
        parents = {item["id"]: item["title"] for item in ont}
        story.extend(_record(item, sources, parents, class_anchors[item["id"]]) for item in ont)
    if tax:
        profiles = [item for item in tax if item.get("subtype") == "Product profile"]
        others = [item for item in tax if item.get("subtype") != "Product profile"]
        parents = {item["id"]: item["title"] for item in tax}
        if not include_specimens:
            _reader_classifications(story, roots, tax, sources, tax_anchors)
        elif others:
            _section(story, "Classification records", "taxonomy-records")
            story.extend(_record(item, sources, parents, tax_anchors[item["id"]]) for item in others)
        if profiles and has_comparisons and include_specimens:
            _section(story, "Products in scope", "profiles")
            rows = [[_p(label, "eyebrow") for label in ("Product", "Category", "Reference")]]
            for item in profiles:
                edge = item.get("evidence") or {}
                source = sources.get(edge.get("source_id"))
                reference = ""
                if source:
                    reference = f'<a href="#src-{source[0]}" color="{BRAND}">Source {source[0]:02d}</a>'
                elif _http(item.get("reference")):
                    reference = _link(item["reference"], "Original document")
                rows.append(
                    [
                        Paragraph(
                            f'<a name="{tax_anchors[item["id"]]}"/>{_markup(item["title"])}'
                            + _approval_tag(item.get("approval_status")), STYLES["body"]
                        ),
                        _p(parents.get(edge.get("target_id"), "")),
                        Paragraph(reference, STYLES["small"]),
                    ]
                )
            width = report.width - 12
            story.append(
                Table(
                    rows,
                    colWidths=[width * 0.34, width * 0.46, width * 0.2],
                    repeatRows=1,
                    style=TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(PALE)]),
                            ("LINEBELOW", (0, 0), (-1, 0), 0.65, colors.HexColor(BRAND)),
                        ]
                    ),
                )
            )
        elif profiles and include_specimens:
            if len(profiles) >= 6:
                story.append(PageBreak())
            _section(story, "Product profiles", "profiles")
            story.extend(_record(item, sources, parents, tax_anchors[item["id"]]) for item in profiles)
    if not include_specimens and (ont or groups["glossary"]):
        from .domain_report_vocabulary import draw_reader_glossary
        draw_reader_glossary(story, snapshot, groups, sources, class_anchors, record_anchors,
                             topic_readers=list(reader_definitions.values()))
    for kind in (("glossary", "evaluation", "operator") if include_specimens else ("evaluation", "operator")):
        if groups[kind]:
            if kind == "glossary" and reviewed_topics:
                _section(
                    story,
                    "Catalog glossary",
                    kind,
                    f"{len(groups[kind])} separately maintained glossary records in this domain.",
                )
            else:
                _section(story, GROUPS[kind], kind)
            for item in groups[kind]:
                entry = snapshot.get("glossary_evidence", {}).get(item["id"]) if kind == "glossary" else None
                story.append(_record(item, sources, anchor=record_anchors[kind, item["id"]], glossary_entry=entry))
    if not include_specimens:
        for n, topic in enumerate(topics):
            study = models[topic["id"]]
            if study["model"].get("specimen_cases"):
                _specimen_validation(story, study, topic, n, sources, report.width - 12, detailed=False)
        specimen_ids = {s["id"] for bundle in models.values() for s in bundle.get("subjects", [])}
        candidates = [row for row in tax if specimen_ids and row.get("subtype") == "Product profile"
                      and row["id"] not in specimen_ids]
        if candidates:
            _section(story, "Products awaiting comparison", "candidate-profiles",
                     "These approved product profiles await comparison in a domain study.")
            story.extend(_record(row, sources) for row in candidates)
    if sources and include_specimens:
        _section(
            story,
            "Source register",
            "sources",
            "Open a reference to read the original. Source numbers in the report link back to this register.",
        )
        first_by_digest = {}
        for number, record in sources.values():
            digest = (record.get("document") or {}).get("sha256")
            links = [d.source_links[record["id"]] for d in directories if record["id"] in d.source_links]
            story.append(_source(number, record, operators, first_by_digest.get(digest), links))
            if digest:
                first_by_digest.setdefault(digest, number)
    if include_specimens:
        for directory in directories:
            directory.draw(story)
    else:
        if sources:
            from .domain_report_vocabulary import draw_source_table
            draw_source_table(story, sources, report.width - 12)
        for topic in topics:
            if topic["schema_reviewed"] and topic["schema_node_ids"]:
                story.append(PageBreak())
                _schema_term_index(story, topic, report.width - 12)
        from .domain_report_validation import draw_validation_questions
        draw_validation_questions(story, snapshot, topics, sources)
    report.build(story, onFirstPage=frame, onLaterPages=frame)
    return stream.getvalue()
