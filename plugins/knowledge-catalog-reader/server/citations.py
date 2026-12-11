"""Read one cited witness without forwarding an entire source document to the host."""

import hashlib

from records import select_record


DOCUMENT_PAGE = 16000
QUOTE_DISPLAY = 1200
CONTEXT_CHARS = 120


def _document_page(page, args, offset, length, *, limit=DOCUMENT_PAGE, direct=False):
    """Validate one capture page and reconstruct its exact Unicode text for hashing."""
    if (direct and page.get("origin") != "google_snapshot"
            or not direct and page.get("origin") not in (None, "editorial_workspace")):
        raise ValueError("The document page did not originate in the selected Google snapshot or editorial workspace.")
    header = page["document"]
    if (page["domain_id"] != args["domain_id"] or type(page["domain_revision"]) is not int
            or page["domain_revision"] != args["expected_revision"]
            or header["source_id"] != args["source_id"] or header["sha256"] != args["sha256"]
            or type(header["text_length"]) is not int or header["text_length"] < 0
            or (length is not None and length != header["text_length"])):
        raise ValueError("The captured passage belongs to a different document version or scope.")
    length = header["text_length"]
    if offset > length:
        raise ValueError(f"The character offset is past the end of this {length}-character document.")
    end = min(offset + limit, length)
    if (page["next_offset"] != (end if end < length else None)
            or page["next_offset"] is not None and type(page["next_offset"]) is not int):
        raise ValueError("The captured document returned an inconsistent continuation.")
    pieces, ranges, last = [], [], offset
    for part in page["passages"]:
        start, text = part["offset"], part["text"]
        if (type(start) is not int or start < last or not isinstance(text, str) or not text
                or start + len(text) > end or not isinstance(part["locator"], str)):
            raise ValueError("The captured document returned an inconsistent passage range.")
        # Captures separate paragraphs with two newlines. A page may split that separator.
        gap = start - last
        if gap > 2 or (ranges and gap != 2) or (not last and gap) or not part["locator"]:
            raise ValueError("The document page has an invalid paragraph boundary.")
        pieces.extend(("\n" * gap, text))
        ranges.append({"locator": part["locator"], "offset": start, "length": len(text)})
        last = start + len(text)
    if end - last > 2 or end == length and last != length:
        raise ValueError("The document page omitted text within its requested range.")
    pieces.append("\n" * (end - last))
    return length, "".join(pieces), ranges


async def _document_match(call, pin):
    direct = "google_document" in pin
    args = pin.get("google_document") if direct else (pin.get("workspace_document") or {}).get("arguments")
    quote, locator = pin.get("quote"), pin.get("locator")
    if not args or not quote or not locator:
        return {"state": "no_pinned_quotation"}
    if direct:
        return await call("read_domain_witness", {**args, "quote": quote, "locator": locator})
    scope = {"origin": "editorial_workspace", "workspace_revision": args["expected_revision"]}
    scope.update(source_id=args["source_id"], sha256=args["sha256"], locator=locator)
    offset, length = 0, None
    digest = hashlib.sha256()
    tail, last_end, match, saw_locator = "", None, None, False
    while True:
        try:
            page = await call("read_domain_document", {**args, "offset": offset, "limit": DOCUMENT_PAGE})
        except RuntimeError as exc:
            state = {"The specified domain does not contain that document version.": "pinned_version_missing",
                     "The revision changed. Reopen the domain and try again.": "workspace_revision_changed"}.get(str(exc))
            if state:
                return {**scope, "state": state}
            raise
        length, page_text, _ = _document_page(page, args, offset, length)
        digest.update(page_text.encode("utf-8"))
        for part in page["passages"]:
            if part["locator"] != locator:
                continue
            # A page may split one passage. A noncontiguous occurrence identifies
            # a second passage with the same locator, even if only one has the quote.
            if saw_locator and part["offset"] != last_end:
                return {**scope, "state": "ambiguous_quotation"}
            saw_locator = True
            start = part["offset"] - len(tail)
            text = tail + part["text"]
            at = text.find(quote)
            while at >= 0:
                absolute = start + at
                if match is not None and absolute != match["quote_offset"]:
                    return {**scope, "state": "ambiguous_quotation"}
                left, right = max(0, at - CONTEXT_CHARS), at + len(quote) + CONTEXT_CHARS
                if len(quote) > QUOTE_DISPLAY:
                    right = at + QUOTE_DISPLAY
                excerpt = text[left:right]
                if match is None or len(excerpt) > len(match["excerpt"]):
                    match = {"quote_offset": absolute, "quote_length": len(quote), "excerpt_offset": start + left,
                             "excerpt": excerpt}
                at = text.find(quote, at + 1)
            last_end = part["offset"] + len(part["text"])
            # Revisit a match near a page break with both margins intact.
            tail = text[-(len(quote) + 2 * CONTEXT_CHARS):]
        offset = page["next_offset"]
        if offset is None:
            break
    if digest.hexdigest() != args["sha256"]:
        raise ValueError("The captured document text differs from the citation's SHA-256.")
    if match:
        return {**scope, "state": "verified", **match}
    return {**scope, "state": "quotation_mismatch" if saw_locator else "locator_missing"}


async def select_citation(call, reference, content_key, citation_index, revision, status, origin, project=None,
                          expected_publication=None):
    if type(citation_index) is not int or citation_index < 0:
        raise ValueError("Choose a nonnegative citation index.")
    selected = await select_record(call, reference, content_key, revision, status, origin, project, expected_publication)
    record = selected.identity
    if selected.row is None:
        return record, None, None
    pins = await selected.references()
    if citation_index >= len(pins):
        raise ValueError(f"This record version has {len(pins)} citations. Choose an available zero-based index.")
    record.update(state="ready", citation_index=citation_index, source_reference_count=len(pins))
    return record, selected.call, pins[citation_index]


async def read_citation(call, reference, content_key, citation_index, revision, status, origin, project=None,
                        expected_publication=None):
    record, scoped_read, pin = await select_citation(call, reference, content_key, citation_index,
                                                     revision, status, origin, project, expected_publication)
    if pin is None:
        return record
    embedded = {k: v for k, v in pin.items() if k not in ("workspace_document", "google_document")}
    quote = embedded.get("quote", "")
    if len(quote) > QUOTE_DISPLAY:
        embedded.update(quote=quote[:QUOTE_DISPLAY], quote_truncated=True)
    return {**record, "citation": {**embedded, "origin": record["origin"]},
            "document_passage": await _document_match(scoped_read, pin)}
