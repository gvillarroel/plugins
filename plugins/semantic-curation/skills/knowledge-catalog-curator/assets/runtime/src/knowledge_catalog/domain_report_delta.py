"""Render only editorial changes and their evidence in the selected domain."""

import json
import re
from difflib import SequenceMatcher
from io import BytesIO
from xml.sax.saxutils import quoteattr

from reportlab.lib import colors
from reportlab.platypus import CondPageBreak, PageBreak, Paragraph, Spacer, Table, TableStyle

from .domain_approval import content_review
from .domain_report import (
    BOLD,
    BRAND,
    FONT,
    INK,
    LEFT,
    MUTED,
    PAGE_H,
    PAGE_W,
    RULE,
    STYLES,
    TINT,
    _http,
    _internal,
    _link,
    _markup,
    _p,
    _reader_field,
    _report_source,
    _register_fonts,
    _Report,
    _short,
    _style,
)

TYPES = {"context": "Context", "glossary": "Glossary term", "concept": "Ontology concept",
         "ontology": "Ontology class", "relation": "Ontology relationship", "category": "Topic category",
         "taxonomy": "Taxonomy record", "source": "Source", "analysis": "Topic analysis"}
CHANGES = {"added": "Addition", "modified": "Modification", "deleted": "Deletion", "unknown": "Unclassified change"}
ADDED = _style("Proposed passage", 10, 14.5, color="#6d1222", leftIndent=7, rightIndent=3,
               backColor=colors.HexColor("#ffffff"), borderColor=colors.HexColor(BRAND),
               borderWidth=0.5, borderPadding=4, spaceBefore=3, spaceAfter=7)
REMOVED = _style("Passage to remove", 10, 14.5, color="#4f4f4f", leftIndent=7, rightIndent=3,
                 backColor=colors.HexColor("#e7e7e7"), borderPadding=4, spaceBefore=3, spaceAfter=7)
FIELDS = {"label": "Title", "description": "Description", "reference": "Reference", "subtype": "Record type",
          "source_ids": "Assigned sources", "sha256": "Capture SHA-256", "locator": "Location",
          "url": "URL", "source_id": "Source", "target_id": "Target", "from_id": "Subject", "to_id": "Object",
          "origin": "Origin", "passage_count": "Passages", "text_length": "Captured characters"}


def _field_name(path):
    parts = [p for p in path.split(".") if p != "attributes"]
    return " / ".join(FIELDS.get(p, p.replace("_", " ").capitalize()) for p in parts)


def _scalar(value):
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _source_description(text):
    """Extract a quoted description from captured document front matter."""
    match = re.match(r'^\s*description:\s*(?=")', text)
    if match:
        remainder = text[match.end():]
        try:
            description, end = json.JSONDecoder().raw_decode(remainder)
        except ValueError:
            return text
        tail = remainder[end:].strip()
        if not tail or re.match(r"^[\w-]+:\s", tail):
            return description
    return text


def _flat_fields(value, path=""):
    """Produce readable, complete leaves, including the sequence in compound values."""
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _flat_fields(child, f"{path}.{key}" if path else key)
    elif isinstance(value, (list, tuple)):
        if all(not isinstance(x, (dict, list, tuple)) for x in value):
            yield path, ", ".join(_scalar(x) for x in value)
        else:
            for index, child in enumerate(value, 1):
                yield from _flat_fields(child, f"{path}.{index}")
    else:
        yield path, value


def _marked_text(before, after):
    """Mark inserted/replaced and removed words; retained text remains readable in both versions."""
    def words(text):
        return re.findall(r"\s+|\w+|[^\w\s]", _scalar(text))

    old, new = words(before), words(after)
    left, right = [], []
    for tag, a, b, c, d in SequenceMatcher(None, old, new).get_opcodes():
        original = _markup("".join(old[a:b]))
        result = _markup("".join(new[c:d]))
        left.append(original if tag == "equal" else f'<font color="#4f4f4f" backColor="#e7e7e7"><strike>{original}</strike></font>' if original else "")
        right.append(result if tag == "equal" else f'<font name="{BOLD}" color="#6d1222" backColor="{TINT}"><u>{result}</u></font>' if result else "")
    return "".join(left), "".join(right)


class _Sources:
    """Resolve source coordinates against this domain, including evidenced previous captures."""

    def __init__(self, snapshot, rows):
        self.domain = snapshot["domain"]["id"]
        self.records = {}
        self.anchors = {}
        self.numbers = {}
        self.external = {}
        self.specimens = set()
        self.targets = {f"record/{i['kind']}/{i['id']}": i["title"] for i in snapshot["items"]}
        self.changed = {r["key"]: f"change-{i}" for i, r in enumerate(rows)}
        for row in rows:
            self.targets[row["key"]] = row["label"]
        for tid, bundle in snapshot.get("ontology_models", {}).items():
            if (bundle["domain_id"], bundle["topic_id"]) != (self.domain, tid):
                raise ValueError("The change report contains an ontology outside the selected domain or topic.")
            for node in bundle["model"]["concepts"]:
                self.targets.setdefault(f"topic/{tid}/concept/{node['id']}", node["label"])
            self.specimens.update(s["id"] for s in bundle.get("subjects", []))
        for item in snapshot["items"]:
            if item.get("domain_id") != snapshot["domain"]["id"]:
                raise ValueError("The report contains a record outside the selected domain.")
            if item["kind"] == "source":
                self.records[item["id"]] = item
        for index, row in enumerate(rows):
            if row["category"] != "source" or not row["key"].startswith("record/source/"):
                continue
            sid = row["key"].removeprefix("record/source/")
            self.anchors[sid] = f"change-{index}"
            self.numbers[sid] = len(self.numbers) + 1
            # A previously approved source can have a pending deletion or a different capture.
            for side in ("before", "after"):
                value = row.get(side) or {}
                attrs = value.get("attributes") or {}
                doc = attrs.get("document") or {}
                if doc.get("sha256"):
                    self.external[sid, doc["sha256"]] = doc.get("url") or attrs.get("reference")
                if sid not in self.records and value:
                    self.records[sid] = dict(id=sid, title=value["label"], reference=attrs.get("reference"), document=doc)
        for sid, record in self.records.items():
            doc = record.get("document") or {}
            if doc.get("sha256"):
                self.external[sid, doc["sha256"]] = doc.get("url") or record.get("reference")

    def target(self, row, label, ident):
        if label == "operator_id":
            key = f"record/operator/{ident}"
        elif label == "target_id":
            key = f"record/{row['category']}/{ident}"
        else:
            key = f"topic/{row.get('topic_id', '')}/concept/{ident}"
        title = self.targets.get(key, ident)
        return _internal(self.changed[key], title) if key in self.changed else _markup(title)

    def ref(self, sid):
        if sid not in self.records:
            return _markup(f"Unresolved source in this domain ({sid})")
        number = self.numbers.setdefault(sid, len(self.numbers) + 1)
        return _internal(self.anchors.get(sid, f"delta-source-{number}"), f"[{number}] {self.records[sid]['title']}")

    def evidence(self, story, citations):
        for w in citations:
            if w.get("domain_id", self.domain) != self.domain:
                raise ValueError("The change cites a source outside the selected domain.")
            sid = w.get("source_id")
            if not sid:
                continue
            mark = self.ref(sid)
            if sid not in self.records:
                story.append(_reader_field("Evidence", mark, "cite"))
                continue
            sha = w.get("sha256")
            if w.get("locator"):
                mark += " · " + _markup(w["locator"])
            current = (self.records[sid].get("document") or {}).get("sha256")
            if sha and sha != current:
                prior_url = self.external.get((sid, sha))
                if prior_url:
                    mark += " · " + _link(prior_url, "Historical capture " + sha)
                else:
                    mark += " · " + _markup("Recorded capture " + sha + " (current source differs or is unavailable)")
            if w.get("quote"):
                mark += "<br/>“" + _markup(w["quote"]) + "”"
            story.append(_reader_field("Evidence", mark, "cite"))

    def register(self, story):
        rows = [(sid, number) for sid, number in self.numbers.items() if sid not in self.anchors]
        if not rows:
            return
        heading = _p("Referenced sources", "section")
        heading.section_key = "delta-references"
        story.extend((CondPageBreak(80), heading))
        for sid, n in rows:
            record = self.records[sid]
            doc = record.get("document") or {}
            url = doc.get("url") or record.get("reference")
            story.append(Paragraph(f'<a name="delta-source-{n}"/>' + _link(url, f"[{n}] {record['title']}"), STYLES["title"]))
            if doc.get("sha256"):
                story.append(_reader_field("Capture SHA-256", _markup(doc["sha256"]), "small"))


def _display_value(row, path, value, sources):
    if path == "source_ids" and isinstance(value, list):
        return ", ".join(sources.ref(s) for s in value)
    if path.endswith("source_id"):
        return sources.ref(value)
    if path in {"operator_id", "target_id", "subject", "object", "canonical_id"}:
        return sources.target(row, path, value)
    return _link(value, value) if isinstance(value, str) and _http(value) else _markup(_scalar(value))


def _value(story, row, value, sources, detailed):
    fields = value.get("attributes") or {}
    description = value.get("description")
    if description and not detailed and row["category"] == "source":
        description = _source_description(description)
    if description:
        if row["change"] == "added":
            story.append(Paragraph(_markup(description), ADDED))
        elif row["change"] == "deleted":
            story.append(Paragraph("<strike>" + _markup(description) + "</strike>", REMOVED))
        else:
            story.append(_p(description))
    citations = value.get("evidence") or []
    source_ids = set(value.get("source_ids", [])) - {c.get("source_id") for c in citations}
    if source_ids:
        story.append(_reader_field("Assigned sources", ", ".join(sources.ref(s) for s in sorted(source_ids)), "small"))
    # The title, source identity and URL can occur in both the record and its document capture.
    doc = fields.get("document") or {}
    common = {"label", "title", "source_id", "id", "domain_id", "kind"}
    if not detailed:
        common |= {"origin", "document.text_length", "document.passage_count"}
        if fields.get("subtype") in {"Product profile", "Term", "Web document", "Domain context"}:
            common.add("subtype")
    for path, v in _flat_fields(fields):
        if v is None or v == "" or path in common or path in ("document.source_id", "document.title") or (
                path == "reference" and (v == doc.get("url") or
                any(v == sources.external.get((w.get("source_id"), w.get("sha256"))) for w in citations))):
            continue
        story.append(_reader_field(_field_name(path), _display_value(row, path, v, sources), "small"))
    if row["category"] == "source":
        sid = row["key"].removeprefix("record/source/")
        citations = [w for w in citations if w.get("quote") or w.get("locator") or w.get("source_id") != sid]
    sources.evidence(story, citations)


def _edit(story, field, sources):
    path = field["field"]
    before, after = field["before"], field["after"]
    story.append(_p(_field_name(path), "title"))
    if path == "evidence":
        for label, values, other in (("Previously approved", before or [], after or []), ("If accepted", after or [], before or [])):
            different = [w for w in values if w not in other]
            story.append(_p(label if different else f"{label} · No changed citations on this side.", "small"))
            sources.evidence(story, different)
        return
    if any(isinstance(v, (list, dict)) for v in (before, after)):
        left = dict(_flat_fields(before, path))
        right = dict(_flat_fields(after, path))
        for key in dict.fromkeys((*left, *right)):
            if left.get(key) != right.get(key):
                if key != path:
                    story.append(_p(_field_name(key), "small"))
                _text_pair(story, left.get(key), right.get(key))
    else:
        _text_pair(story, before, after)


def _text_pair(story, before, after):
    old, new = _marked_text(before, after)
    if isinstance(before, str) and _http(before):
        old = f'<a href={quoteattr(before)}>{old}</a>'
    if isinstance(after, str) and _http(after):
        new = f'<a href={quoteattr(after)}>{new}</a>'
    story.append(_reader_field("Previously approved", old))
    story.append(_reader_field("If accepted", new))


def _item(story, row, index, sources, detailed):
    before, after = row.get("before"), row.get("after")
    value = after or before or {}
    change = row["change"]
    record_type = TYPES.get(row["category"], row["category"].capitalize())
    if row["category"] == "taxonomy" and row["key"].removeprefix("record/taxonomy/") in sources.specimens:
        record_type = "Validation specimen"
    elif (value.get("attributes") or {}).get("subtype") == "Product profile":
        record_type = "Product profile"
    symbol = {"added": "+", "deleted": "−", "modified": "±"}.get(change, "")
    label = f"{symbol} {CHANGES.get(change, 'Change')} · {record_type}"
    if row.get("topic_id"):
        label += " · " + row["topic_id"]
    key = f"change-{index}"
    story.extend((CondPageBreak(85), Spacer(1, 6), _p(label.upper(), "eyebrow")))
    title = row["label"]
    if row["category"] == "source":
        sid = row["key"].removeprefix("record/source/")
        if sid in sources.numbers:
            title = f"[{sources.numbers[sid]}] {title}"
    ink = {"added": BRAND, "deleted": "#4f4f4f"}.get(change, INK)
    heading = Paragraph(f'<a name="{key}"/><font color="{ink}">{_markup(title)}</font>', STYLES["title"])
    heading.section_key = key
    heading.outline_level = 1
    story.append(heading)
    if row["key"] in sources.taxonomy_ids:
        story.append(_reader_field("Hierarchy", _internal("delta-taxonomy", f"Taxonomy change {sources.taxonomy_ids[row['key']]}"), "small"))
    placement = {"context": "Domain context", "glossary": "Glossary", "source": "Sources",
                 "ontology": "Glossary", "concept": "Glossary", "category": "Glossary"}
    destination = placement.get(row["category"])
    if (record_type == "Product profile" and sources.specimens
            and row["key"].removeprefix("record/taxonomy/") not in sources.specimens):
        destination = "Products awaiting comparison"
    if destination and change != "deleted":
        story.append(_reader_field("Report section", _markup(destination), "small"))
    if change == "added":
        _value(story, row, after, sources, detailed)
    elif change == "deleted":
        if before is not None:
            _value(story, row, before, sources, detailed)
        else:
            story.append(_p("The previous content is unavailable.", "small"))
        story.append(_reader_field("If accepted", "This entry will be removed."))
    elif not row.get("before_available") or before is None:
        story.append(_p("The previous content is unavailable. The proposed entry follows.", "small"))
        if after:
            _value(story, row, after, sources, detailed)
    elif row["changed_fields"]:
        for field in row["changed_fields"]:
            _edit(story, field, sources)
        if not any(f["field"].startswith(("evidence", "source_ids")) for f in row["changed_fields"]):
            citations = after.get("evidence", [])
            if row["category"] == "analysis":
                changed_sources = {match[1] for f in row["changed_fields"]
                                   if (match := re.search(r"(?:^|\.)sources\[([^\]]+)\]", f["field"]))}
                citations = [w for w in citations if w.get("source_id") in changed_sources]
            sources.evidence(story, citations)
    else:
        story.append(_p("The recorded content version changed. The available fields have the same values.", "small"))


def build_change_report(snapshot, *, detailed=False, google_table=None, google_location=None):
    from .domain_approval import snapshot_approval_delta
    from .domain_report_delta_graph import LABELS, add_change_graphs, change_graphs
    from .domain_report_delta_taxonomy import add_taxonomy_changes, taxonomy_changes

    review = content_review(snapshot)
    delta = snapshot_approval_delta(snapshot)
    domain = snapshot["domain"]
    if (delta["domain_id"], delta["revision"]) != (domain["id"], domain["revision"]):
        raise ValueError("The change report belongs to another domain or revision.")
    priority = {"context": 0, "concept": 1, "ontology": 2, "relation": 3, "category": 4, "glossary": 5,
                "taxonomy": 6, "source": 9}
    rows = sorted(delta["rows"], key=lambda r: (r["key"] != "domain/description",
                  not r["key"].endswith("/scope"), priority.get(r["category"], 8), r["label"].casefold(), r["key"]))
    counts, context = delta["counts"], review["context"]
    context_state = "Partially approved" if context["approved"] and context["pending"] else context["status"].capitalize()
    counts_text = " · ".join(f"{counts[k]} {CHANGES[k].lower()}{'' if counts[k] == 1 else 's'}"
                             for k in ("added", "modified", "deleted"))
    if counts.get("unknown"):
        counts_text += f" · {counts['unknown']} unclassified"
    footer = (f"Context: {context_state} ({context['approved']} approved, {context['pending']} pending)"
              f"    ·    Pending definitions: {review['definitions']['pending']}")
    _register_fonts()
    sources = _Sources(snapshot, rows)
    graphs = change_graphs(snapshot, rows)
    hierarchy = taxonomy_changes(snapshot, rows)
    keys = dict.fromkeys(link["key"] for link in hierarchy)
    sources.taxonomy_ids = {key: f"T{i}" for i, key in enumerate(keys, 1)}
    stream = BytesIO()
    doc = _Report(stream, leftMargin=LEFT, rightMargin=LEFT, topMargin=52, bottomMargin=52,
                  pagesize=(PAGE_W, PAGE_H), invariant=True, lang="en", author="Knowledge Catalog",
                  title=f"{domain['title']} | Pending changes", subject=google_table)

    def frame(c, report):
        c.saveState()
        c.setFillColor(BRAND)
        c.rect(LEFT, PAGE_H - 32, 12, 3, fill=1, stroke=0)
        c.setFont(BOLD, 8)
        c.setFillColor(INK)
        c.drawString(LEFT + 18, PAGE_H - 33, "GOOGLE KNOWLEDGE CATALOG" if google_table else "KNOWLEDGE CATALOG")
        c.setFont(FONT, 8)
        c.drawRightString(PAGE_W - LEFT, PAGE_H - 33, _short(f"{domain['title']} · Pending changes", 320, FONT, 8))
        c.setStrokeColor(RULE)
        c.line(LEFT, 43, PAGE_W - LEFT, 43)
        c.setFillColor(INK)
        c.drawString(LEFT, 30, footer)
        c.setFont(FONT, 7.5)
        c.setFillColor(MUTED)
        c.drawString(LEFT, 16, f"Revision {domain['revision']}   ·   {counts_text}")
        c.drawRightString(PAGE_W - LEFT, 16, f"Page {report.page}")
        c.restoreState()

    baseline = delta["baseline_revision"]
    version = f"APPROVED BASELINE r{baseline}" if baseline is not None else "NO APPROVED BASELINE"
    story = [_p(f"{domain['title']}   /   {version}   /   REVISION {domain['revision']}", "eyebrow")]
    heading = _p("Domain context" if graphs or hierarchy or any(r["category"] == "context" for r in rows) else "Pending changes", "hero")
    heading.section_key = "delta-summary"
    story.append(heading)
    n = len(rows)
    if n:
        story.append(_p(f"{n} {'entry awaits' if n == 1 else 'entries await'} editorial approval.", "lead"))
    cells = [[Paragraph(f'<font name="{BOLD}" size="17">{counts[k]}</font><br/>{CHANGES[k]}'
                        f'{"" if counts[k] == 1 else "s"}', STYLES["body"])
              for k in ("added", "modified", "deleted")]]
    table = Table(cells, colWidths=[(doc.width - 12) / 3] * 3)
    table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#e7e7e7")),
                               ("LINEABOVE", (0, 0), (-1, 0), 1.5, colors.HexColor(BRAND)),
                               ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    story.extend((table, Spacer(1, 8)))
    story.append(_report_source(google_table, google_location))
    if rows:
        legend = []
        if counts["added"]:
            legend.append("Burgundy passages show additions as they would appear if accepted.")
        if counts["deleted"]:
            legend.append("Struck-through entries would be removed.")
        if counts["modified"]:
            legend.append("In edits, struck-through words would be removed and underlined words added.")
        if legend:
            story.append(_p(" ".join(legend), "small"))
        first_detail = 0
        relation_keys = {row["key"] for row in rows if row["category"] == "relation"}
        shown = {key for group in graphs for key in group["keys"].values()}
        undrawn = len(relation_keys - shown)
        if undrawn:
            label = "pending relationship" if undrawn == 1 else "pending relationships"
            story.append(_p(f"The change details list {undrawn} additional {label}. Drawing an arrow requires a "
                            "reviewed schema triple and a matching source passage.", "small"))
        if graphs or hierarchy:
            if rows[0]["key"] == "domain/description" or rows[0]["key"].endswith("/scope"):
                _item(story, rows[0], 0, sources, detailed)
                first_detail = 1
            elif domain.get("description") and review["entries"].get("domain/description", {}).get("status") == "approved":
                story.append(_reader_field("Approved domain context", _markup(domain["description"])))
        if graphs:
            story.append(_p("Ontology changes", "title"))
            for index, group in enumerate(graphs):
                graph = group["graph"]
                title = f"{graph['title']} · {LABELS[group['change']]} · {len(graph['nodes'])} concepts, {len(graph['edges'])} relationships"
                story.append(Paragraph(_internal(f"delta-graph-{index}-graph-1", title), STYLES["body"]))
            changed_groups = []
            for group in graphs:
                for category in group["graph"]["groups"]:
                    key = f"topic/{group['topic']}/category/{category['id']}"
                    if key in sources.changed and key not in changed_groups:
                        changed_groups.append(key)
            if changed_groups:
                links = [_internal(sources.changed[key], sources.targets[key]) for key in changed_groups[:6]]
                if len(changed_groups) > len(links):
                    links.append(_internal("delta-details", f"{len(changed_groups) - len(links)} further groups"))
                story.append(_reader_field("Affected concept groups", " · ".join(links), "small"))
            specimens = {row["key"] for row in rows if row["category"] == "taxonomy" and
                         row["key"].removeprefix("record/taxonomy/") in sources.specimens}
            if specimens:
                story.append(_p(f"Validation specimens with pending changes · {len(specimens)}. "
                                "The graph shows reusable concepts and their evidenced relationships.", "small"))
        if hierarchy:
            n = len(hierarchy)
            story.append(_reader_field("Taxonomy changes", _internal("delta-taxonomy", f"{n} affected broader {'link' if n == 1 else 'links'}")))
        if graphs or hierarchy:
            add_change_graphs(story, graphs, sources)
            if hierarchy:
                add_taxonomy_changes(story, hierarchy, sources)
            story.append(PageBreak())
            detail_heading = _p("Change details", "section")
            detail_heading.section_key = "delta-details"
            story.append(detail_heading)
        for i, row in enumerate(rows[first_detail:], first_detail):
            _item(story, row, i, sources, detailed)
        sources.register(story)
    else:
        story.append(_p("No pending changes at this revision.", "body"))
    doc.build(story, onFirstPage=frame, onLaterPages=frame)
    return stream.getvalue()
