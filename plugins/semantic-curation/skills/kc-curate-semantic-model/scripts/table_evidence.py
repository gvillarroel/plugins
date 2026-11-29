"""Verify a split row against pinned original Markdown and its captured cell order."""

import hashlib


def visible(text):
    return " ".join(text.split())


def markdown_tables(text):
    from markdown_it import MarkdownIt

    table = None
    for token in MarkdownIt("commonmark").enable("table").parse(text):
        if token.type == "table_open":
            table = []
        elif table is not None and token.type == "tr_open":
            table.append([])
        elif table is not None and token.type == "inline":
            parts = []
            for child in token.children:
                if child.type in {"text", "code_inline"}:
                    parts.append(child.content)
                elif child.type in {"softbreak", "hardbreak"}:
                    parts.append(" ")
                elif child.type not in {
                    "strong_open",
                    "strong_close",
                    "em_open",
                    "em_close",
                    "link_open",
                    "link_close",
                }:
                    # Rich cells require a renderer that preserves their visible text.
                    parts = None
                    break
            table[-1].append(visible("".join(parts)) if parts is not None else None)
        elif token.type == "table_close":
            yield table
            table = None


def verify_table_row(doc, finding):
    """Return verified, rejected or unknown. A text digest alone cannot attest table structure."""
    request = finding.get("table_row")
    if not isinstance(request, dict) or not isinstance(request.get("key"), dict):
        return "unknown", "missing_row_reference"
    if not doc or not isinstance(doc.get("table_source"), dict):
        return "unknown", "original_structure_unavailable"
    claim_owner = {
        "domain_id": doc["domain_id"],
        "source_id": finding["source_id"],
        "sha256": finding["sha256"],
    }
    if any(
        reference[k] != value
        for reference in (request, request["key"])
        for k, value in claim_owner.items()
        if k in reference
    ):
        return "rejected", "foreign_cell_reference"
    source = doc["table_source"]
    if (
        (
            source.get("domain_id"),
            source.get("source_id"),
            source.get("document_sha256"),
        )
        != (doc["domain_id"], finding["source_id"], finding["sha256"])
        or not doc.get("url")
        or source.get("source_url") != doc["url"]
    ):
        return "rejected", "foreign_table_source"
    if not source.get("retrieved_from") or source["retrieved_from"] != request.get(
        "structure_url"
    ):
        return "rejected", "table_origin_mismatch"
    raw = source.get("text")
    if not isinstance(raw, str) or source.get("format") != "markdown":
        return "unknown", "unsupported_table_source"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    if source.get("sha256") != digest or request.get("structure_sha256") != digest:
        return "rejected", "table_source_digest_mismatch"
    key = request["key"]
    if not all(
        isinstance(x, str) and x.strip()
        for x in (
            key.get("column"),
            key.get("locator"),
            key.get("text"),
            request.get("value_column"),
        )
    ):
        return "unknown", "incomplete_cell_reference"
    capture = doc["passages"]
    order = {p["locator"]: i for i, p in enumerate(capture)}
    if key["locator"] not in order or finding["locator"] not in order:
        return "unknown", "missing_cell_locator"
    key_at, value_at = order[key["locator"]], order[finding["locator"]]
    key_text = visible(key["text"])
    if (
        visible(capture[key_at]["text"]) != key_text
        or finding["quote"] not in capture[value_at]["text"]
    ):
        return "rejected", "captured_cell_mismatch"
    try:
        tables = list(markdown_tables(raw))
    except ImportError:
        return "unknown", "markdown_parser_unavailable"
    matches = []
    for table in tables:
        headers = table[0]
        k, v = key["column"], request["value_column"]
        if k not in headers or v not in headers:
            continue
        if k == v or headers.count(k) != 1 or headers.count(v) != 1:
            return "unknown", "ambiguous_column_header"
        ki, vi = headers.index(k), headers.index(v)
        for row_number, row in enumerate(table[1:], 1):
            if len(row) == len(headers) and row[ki] == key_text:
                matches.append((table, row_number, ki, vi))
    if len(matches) != 1:
        return "unknown", "ambiguous_row_key" if matches else "row_not_found"
    table, row_number, ki, vi = matches[0]
    row = table[row_number]
    if row[vi] is None:
        return "unknown", "unsupported_cell_content"
    if visible(capture[value_at]["text"]) != row[vi]:
        return "rejected", "value_belongs_to_different_row"
    if value_at - key_at != vi - ki:
        return "rejected", "incorrect_cell_order"
    # Bind the original header and all preceding row boundaries to this capture.
    # Adjacency near a matching phrase can also occur in lists or in another table.
    flat = [cell for row in table[: row_number + 1] for cell in row]
    start = key_at - len(table[0]) * row_number - ki
    if start < 0 or flat != [
        visible(p["text"]) for p in capture[start : start + len(flat)]
    ]:
        return "unknown", "table_boundaries_unconfirmed"
    return "verified", "same_captured_table_row"
