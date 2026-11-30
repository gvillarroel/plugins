"""Draw only changed, cited broader links from the selected domain's editorial versions."""

from collections import defaultdict

from reportlab.platypus import CondPageBreak, PageBreak, Paragraph

from .domain_approval import _record_rows, approved_content_base, status_for
from .domain_report import STYLES, _internal, _p, _report_groups
from .domain_report_diagrams import structure_diagrams
from .domain_semantics import pin_document_quote

PIN = ("source_id", "sha256", "locator", "quote", "url")


def _parent(value):
    attrs = (value or {}).get("attributes", {})
    return attrs.get("target_id") if attrs.get("relation") == "broader" else None


def _changed_sides(rows):
    for row in rows:
        if row["category"] != "taxonomy" or row["change"] not in {"added", "modified", "deleted"}:
            continue
        if row["change"] == "modified" and (not row.get("before_available") or not row.get("before") or not row.get("after")):
            continue
        old, new = _parent(row.get("before")), _parent(row.get("after"))
        if old == new:
            continue
        if old:
            yield row, "before", old
        if new:
            yield row, "after", new


def attach_taxonomy_witnesses(conn, snapshot):
    """Check recorded passages, including archived versions, inside the report's snapshot transaction."""
    domain = snapshot["domain"]
    verified, cache = set(), {}
    for row, side, _ in _changed_sides(snapshot["approval_delta"]["rows"]):
        for witness in row[side].get("evidence", []):
            pin = tuple(witness.get(k) for k in PIN)
            if (witness.get("domain_id", domain["id"]) != domain["id"]
                    or not all(isinstance(v, str) and v for v in pin) or pin in verified):
                continue
            status, resolved = pin_document_quote(conn, domain["id"], {"domain_id": domain["id"], **witness}, cache)
            if status in ("current", "historical_verified") and resolved["url"] == witness["url"]:
                verified.add(pin)
    if verified:
        snapshot["_taxonomy_change_witnesses"] = {"domain_id": domain["id"], "revision": domain["revision"],
                                                  "pins": sorted(verified)}


def _nodes(snapshot):
    groups, _ = _report_groups(snapshot)
    specimens = {s["id"] for bundle in snapshot.get("ontology_models", {}).values() for s in bundle.get("subjects", [])}
    omitted = {"Evidence note", "Product profile", "Research specimen", "Validation specimen", "Specimen"}
    return {item["id"]: item for item in groups["taxonomy"]
            if item["id"] not in specimens and item.get("subtype") not in omitted}


def taxonomy_changes(snapshot, rows):
    domain = snapshot["domain"]
    proof = snapshot.get("_taxonomy_change_witnesses")
    if not proof:
        return []
    if (proof["domain_id"], proof["revision"]) != (domain["id"], domain["revision"]):
        raise ValueError("The taxonomy witnesses belong to another domain or revision.")
    pins = {tuple(values) for values in proof["pins"]}
    candidates = list(_changed_sides(rows))
    nodes = {"after": _nodes(snapshot)}
    restored = set()
    if any(side == "before" for _, side, _ in candidates):
        approved, restored = approved_content_base(snapshot)
        nodes["before"] = {i: node for i, node in _nodes(approved).items()
                           if f"record/taxonomy/{i}" in restored or status_for(snapshot, f"record/taxonomy/{i}") == "approved"}
    links = []
    for row, side, parent_id in candidates:
        key = row["key"]
        if not key.startswith("record/taxonomy/") or (side == "before" and key not in restored):
            continue
        child_id = key.removeprefix("record/taxonomy/")
        child, parent = nodes[side].get(child_id), nodes[side].get(parent_id)
        if not child or not parent or child_id == parent_id:
            continue
        version = row[side]
        raw, = _record_rows({"id": domain["id"]}, [child])
        evidence = child.get("evidence") or {}
        pin = tuple(evidence.get(k) for k in PIN)
        if (raw["content_sha256"] != version.get("content_sha256") or evidence.get("relation") != "broader"
                or evidence.get("target_id") != parent_id or pin not in pins
                or not any(w.get("domain_id", domain["id"]) == domain["id"] and tuple(w.get(k) for k in PIN) == pin
                           for w in version.get("evidence", []))):
            continue
        links.append({"key": key, "side": side, "parent_id": parent_id, "parent": parent["title"], "child": child["title"]})
    return sorted(links, key=lambda r: (r["side"] != "before", r["parent"].casefold(), r["parent_id"],
                                         r["child"].casefold(), r["key"]))


def add_taxonomy_changes(story, links, sources):
    story.append(PageBreak())
    heading = _p("Taxonomy changes", "section")
    heading.section_key = "delta-taxonomy"
    story.extend((heading, _p("Each branch joins a broader category to its narrower categories. "
                              "Select a marked category to read its change and source evidence.", "deck")))
    grouped = defaultdict(lambda: defaultdict(list))
    for link in links:
        grouped[link["side"]][link["parent_id"], link["parent"]].append(link)
    for side, groups in grouped.items():
        symbol, change = ("−", "deleted") if side == "before" else ("+", "added")
        label = "Previously approved · Links proposed for removal" if side == "before" else "If accepted · Proposed links"
        story.extend((CondPageBreak(100), _p(label, "title")))
        branches = []
        for (parent_id, label), children in groups.items():
            root = {"label": label, "change": change, "anchor": sources.changed.get("record/taxonomy/" + parent_id)}
            branches.append((root, [{"label": f"{symbol} {sources.taxonomy_ids[c['key']]} · {c['child']}",
                                     "change": change, "anchor": sources.changed[c["key"]]} for c in children]))
        story.extend(structure_diagrams(None, branches, headings=("Broader category", "Narrower category")))
    story.append(Paragraph(_internal("delta-summary", "Domain context"), STYLES["small"]))
