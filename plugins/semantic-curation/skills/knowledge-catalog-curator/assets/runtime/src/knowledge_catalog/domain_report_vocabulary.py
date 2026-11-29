"""Render the reader's glossary and a domain-scoped bibliography."""

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit

from reportlab.lib import colors
from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table


def _profile(domain):
    return json.loads(Path(__file__).with_name("reader_vocabulary.json").read_bytes()).get(domain, {})


def _identity(item):
    return item["kind"] + "/" + item["id"]


def _definition_digest(item):
    content = json.dumps([item["title"], item.get("description", "")], ensure_ascii=False, separators=(",", ":"))
    return sha256(content.encode("utf-8")).hexdigest()


def _coordinates(cite):
    return tuple(cite.get(k) for k in ("source_id", "sha256", "locator", "quote"))


def _current(cite, sources, domain):
    source = sources.get(cite.get("source_id"))
    if not source or not all(_coordinates(cite)) or cite.get("domain_id", domain) != domain:
        return False
    _, item = source
    document = item.get("document") or {}
    return (item.get("domain_id", domain) == domain and item["id"] == cite["source_id"]
            and document.get("source_id", item["id"]) == item["id"] and document.get("sha256") == cite["sha256"]
            and cite.get("source_is_current", True))


def reader_entries(snapshot, groups, sources):
    """Keep separate record identities unless both sides of a reviewed equivalence still match."""
    domain = snapshot["domain"]["id"]
    profile = _profile(domain)
    terms = {}
    for kind in ("glossary", "ontology"):
        for item in groups[kind]:
            if item.get("domain_id", domain) != domain:
                raise ValueError("The vocabulary record belongs to another domain.")
            primary = item.get("evidence") or {}
            supporting = []
            archived = None
            entry = snapshot.get("glossary_evidence", {}).get(item["id"]) if kind == "glossary" else None
            if entry is not None:
                if (entry["domain_id"], entry["id"], entry["definition"]) != (domain, item["id"], item.get("description")):
                    raise ValueError("The glossary evidence belongs to another domain or definition.")
                primary = entry["definition_citation"] or {}
                if entry["definition_status"] != "verbatim":
                    primary = {}
                elif primary.get("source_is_current") is False and primary.get("source_id") in sources:
                    archived = primary
                for cite in entry["supporting_passages"]:
                    if (cite["domain_id"], cite["term_id"], cite["definition_sha256"]) != (domain, item["id"], entry["definition_sha256"]):
                        raise ValueError("The supporting passage belongs to another domain, term or definition.")
                    if cite["version_status"] == "current":
                        supporting.append(cite)
            evidence = [r for r in [primary, *supporting] if _current(r, sources, domain)]
            terms[_identity(item)] = {"item": item, "citations": evidence, "review": {}, "members": [],
                                      "status": entry["definition_status"] if entry else None,
                                      "archived": archived,
                                      "review_issues": entry["review_issues"] if entry else []}
    for key, term in terms.items():
        note = profile.get(key)
        if not note or note["record_sha256"] != _definition_digest(term["item"]):
            continue
        owner = terms.get(note.get("witness_record", key))
        if not owner or _definition_digest(owner["item"]) != note.get("witness_record_sha256", note["record_sha256"]):
            continue
        if any(_coordinates(note["witness"]) == _coordinates(c) for c in owner["citations"]):
            term["review"] = note
    singles = []
    for key, term in terms.items():
        target = terms.get(term["review"].get("same_meaning_as"))
        if (target and target["review"] and target["item"]["kind"] == "glossary"
                and term["item"].get("approval_status") == target["item"].get("approval_status")
                and term["item"]["kind"] == "ontology" and term["item"]["title"] == target["item"]["title"]):
            target["members"].append(term)
        else:
            singles.append(term)
    return sorted(singles, key=lambda term: (term["item"]["title"].casefold(), _identity(term["item"])))


def _source_link(cite, sources):
    from .domain_report import _internal

    number, _ = sources[cite["source_id"]]
    locator = cite["locator"]
    number_in_document = locator.rsplit(" · ", 1)
    if len(number_in_document) == 2 and number_in_document[1].isdigit():
        return _internal(f"src-{number}", f"{number:02d}\u00a0¶{number_in_document[1]}")
    return _internal(f"src-{number}", f"{number:02d} {locator}")


def draw_reader_glossary(story, snapshot, groups, sources, class_anchors, record_anchors, *, topic_readers=None):
    from .domain_report import (
        STYLES, _approval_tag, _glossary_section, _http, _link, _markup, _p, _reader_field, _record, _review_note, _section,
    )

    terms = reader_entries(snapshot, groups, sources)
    if not terms:
        return
    if topic_readers is None:
        _section(story, "Glossary", "glossary")
    else:
        note = "Follow a linked ontology concept to see its definition and other connections." if topic_readers else ""
        _glossary_section(story, "Catalog terms", "catalog-terms", note)
    titles = Counter(term["item"]["title"].casefold() for term in terms)
    for term in terms:
        item, review = term["item"], term["review"]
        members = [term, *term["members"]]
        anchors = []
        for member in members:
            row = member["item"]
            anchor = class_anchors[row["id"]] if row["kind"] == "ontology" else record_anchors["glossary", row["id"]]
            anchors.append(f'<a name="{anchor}"/>')
        label = item["title"]
        if titles[label.casefold()] > 1:
            label += " · " + ("domain glossary" if item["kind"] == "glossary" else "source ontology") + " · " + item["id"]
        elif review.get("product"):
            label += " · " + review["product"]
        interpretations = []
        for reader in topic_readers or ():
            for member in members:
                links = reader.editorial_links(member["item"], member["citations"])
                if links:
                    interpretations.append(links)
                    break
        connections = interpretations[0] if len(interpretations) == 1 else []
        if not review and item["kind"] == "glossary":
            # Independently maintained questions can supply examples for any domain.
            # Preserve their wording and every current witness through the audit renderer.
            proofs = [r for r in term["citations"] if r.get("claim_id")]
            if proofs:
                entry = snapshot["glossary_evidence"][item["id"]]
                primary = next((r for r in term["citations"] if not r.get("claim_id")), None)
                verified = dict(entry, supporting_passages=proofs, definition_citation=primary)
                story.append(_record(dict(item, title=label), sources, anchor=record_anchors["glossary", item["id"]],
                                     glossary_entry=verified, reader_connections=connections))
                continue
        content = [Paragraph("".join(anchors) + _markup(label) + _approval_tag(item.get("approval_status")), STYLES["title"])]
        definition = review.get("definition") or item.get("description") or "Definition pending review."
        content.append(_p(definition))
        content.extend(connections)
        references = {}
        displayed = set()
        for member in members:
            note = member["review"]
            if member["status"] and member["status"] != "verbatim":
                content.append(_p(_review_note(member["status"]), "small"))
            if archived := member["archived"]:
                content.append(Paragraph("Archived definition source · " + _source_link(archived, sources)
                                         + " · " + _markup(archived["sha256"]), STYLES["small"]))
                content.append(_p(_review_note("historical_verified"), "small"))
            for issue in member["review_issues"]:
                content.append(_p(f"Supporting claim {issue['claim_id']} · {_review_note(issue['reason'])}", "small"))
            if note:
                displayed.add(_coordinates(note["witness"])[:3])
                caption = "Example" if len(members) == 1 else note.get("example_label", "Example")
                content.append(_reader_field(caption, _markup(note["example"]) + " " + _source_link(note["witness"], sources)))
            elif member["citations"]:
                cite = member["citations"][0]
                displayed.add(_coordinates(cite)[:3])
                content.append(_reader_field("Source passage", "“" + _markup(cite["quote"]) + "” " + _source_link(cite, sources), "small"))
            for cite in member["citations"]:
                references.setdefault(_coordinates(cite)[:3], cite)
            if not member["citations"] and _http(member["item"].get("reference")):
                content.append(Paragraph(_link(member["item"]["reference"], "Original reference"), STYLES["small"]))
            if member["item"].get("access"):
                content.append(_p(member["item"]["access"], "small"))
        other = [c for key, c in references.items() if key not in displayed]
        if other:
            content.append(_reader_field("Sources", " · ".join(_source_link(c, sources) for c in other), "small"))
        content.append(Spacer(1, 4))
        story.append(KeepTogether(content))


def draw_source_table(story, sources, width):
    """Every source number is a distinct PDF destination, including identical captures."""
    from .domain_report import BRAND, PALE, STYLES, _approval_tag, _http, _link, _p, _section

    if not sources:
        return
    _section(story, "Sources", "sources")
    rows = [[_p(label, "eyebrow") for label in ("Ref.", "Document", "Origin")]]
    documents = []
    for number, item in sources.values():
        doc = item.get("document") or {}
        url = _http(doc.get("url") or item.get("reference", ""))
        origin = urlsplit(url).hostname if url else item.get("subtype", "")
        title = item.get("title") or doc.get("title") or item["id"]
        if url and title.casefold() in {"web", "web page", "website", "untitled"}:
            title = urlsplit(url).path.strip("/") or title
        description = item.get("description") if not doc.get("sha256") else None
        documents.append((number, title, origin, url, description, item.get("approval_status")))
    titles = Counter((title.casefold(), origin) for _, title, origin, _, _, _ in documents)
    for number, title, origin, url, description, state in documents:
        if url and titles[title.casefold(), origin] > 1:
            parts = urlsplit(url)
            origin = (origin or "") + parts.path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
        document_cell = [Paragraph(_link(url, title) + _approval_tag(state), STYLES["body"])]
        if description and description != title:
            document_cell.append(_p(description, "small"))
        rows.append([
            Paragraph(f'<a name="src-{number}"/>{number:02d}', STYLES["small"]),
            document_cell,
            _p(origin, "small"),
        ])
    story.append(Table(rows, repeatRows=1, splitInRow=1, hAlign="LEFT",
                       colWidths=[width*0.08, width*0.61, width*0.31],
                       style=[("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(PALE)]),
                              ("LINEBELOW", (0, 0), (-1, 0), 0.7, colors.HexColor(BRAND)),
                              ("TOPPADDING", (0, 0), (-1, -1), 1),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
