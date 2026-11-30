"""Read one cited witness without forwarding an entire source document to the host."""

import re

from reader import GOOGLE, LOCAL, _checked_identity, _checked_page, _directory, _google_targets
from reader import _resolve, _source_pins, _workspace_items


DOCUMENT_PAGE = 16000
QUOTE_DISPLAY = 1200
CONTEXT_CHARS = 120


async def _record(call, domain, key, revision, status, cloud, direct=False):
    args = {"domain_id": domain["id"], "expected_revision": revision, "status": status, "kind": "all",
            "limit": 1 if cloud else 100, "offset": 0}
    if cloud:
        args.update(content_key=key, include_values=True)
    elif domain["revision"] != revision:
        raise ValueError("The workspace revision has changed. Reopen the record at its current revision.")

    while True:
        page = await call(GOOGLE if cloud else LOCAL, args)
        _checked_page(page, args)
        if cloud:
            _google_targets(page, domain, args)
            if page["total"] > 1:
                raise ValueError("The Google content key and approval state did not identify one row.")
        for row in page["rows"]:
            _, _, actual_key = _checked_identity(row, cloud, args, revision)
            if actual_key != key:
                if cloud:
                    raise ValueError("Google returned a different record than the requested content key.")
                continue
            local_revision = page["local_revision"] if cloud and not direct else revision
            if row.get("change") == "deleted":
                return []
            items = {} if cloud else await _workspace_items(call, domain, {"rows": [row]})
            pins = _source_pins({**row, "domain_id": domain["id"]}, local_revision, items.get(key), quote_limit=None,
                                direct=direct)
            return pins
        args["offset"] += args["limit"]
        if args["offset"] >= page["total"]:
            return None


def _fragments(page, args, offset, length):
    header = page["document"]
    if (page["domain_id"] != args["domain_id"] or page["domain_revision"] != args["expected_revision"]
            or header["source_id"] != args["source_id"] or header["sha256"] != args["sha256"]
            or type(header["text_length"]) is not int or header["text_length"] < 0
            or (length is not None and length != header["text_length"])):
        raise ValueError("The captured passage belongs to a different document version or scope.")
    end = min(offset + DOCUMENT_PAGE, header["text_length"])
    if page["next_offset"] != (end if end < header["text_length"] else None):
        raise ValueError("The captured document returned an inconsistent continuation.")
    last = offset
    for part in page["passages"]:
        start, text = part["offset"], part["text"]
        if (type(start) is not int or start < last or not isinstance(text, str) or not text
                or start + len(text) > end or not isinstance(part["locator"], str)):
            raise ValueError("The captured document returned an inconsistent passage range.")
        last = start + len(text)
    return header["text_length"]


async def _document_match(call, pin):
    direct = "google_document" in pin
    args = pin.get("google_document") if direct else (pin.get("workspace_document") or {}).get("arguments")
    quote, locator = pin.get("quote"), pin.get("locator")
    if not args or not quote or not locator:
        return {"state": "no_pinned_quotation"}
    scope = ({"origin": "google_snapshot", "revision": args["expected_revision"]} if direct else
             {"origin": "editorial_workspace", "workspace_revision": args["expected_revision"]})
    scope.update(source_id=args["source_id"], sha256=args["sha256"], locator=locator)
    offset, length = 0, None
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
        length = _fragments(page, args, offset, length)
        if direct and page.get("document_table"):
            scope["document_table"] = page["document_table"]
        for part in page["passages"]:
            if part["locator"] != locator:
                continue
            saw_locator = True
            if part["offset"] != last_end:
                tail = ""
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
            # Keep enough of the preceding page to match across the boundary and show nearby text.
            tail = text[-(len(quote) + CONTEXT_CHARS):]
        offset = page["next_offset"]
        if offset is None:
            break
    if match:
        return {**scope, "state": "verified", **match}
    return {**scope, "state": "quotation_mismatch" if saw_locator else "locator_missing"}


async def read_citation(call, reference, content_key, citation_index, revision, status, origin, project=None):
    if (not isinstance(content_key, str) or len(content_key) > 1024
            or not re.fullmatch(r"(?:domain|record|topic)(?:/[A-Za-z0-9_%-][A-Za-z0-9_.%-]*)+", content_key)):
        raise ValueError("Use the exact content_key returned by the catalog reader.")
    if type(citation_index) is not int or citation_index < 0 or type(revision) is not int or revision < 1:
        raise ValueError("Choose a nonnegative citation index and a positive record revision.")
    if status not in ("approved", "pending") or origin not in ("google", "workspace"):
        raise ValueError("Specify the record's approved or pending state and its google or workspace origin.")
    directory = await _directory(call, project, reference)
    matches = _resolve(reference, directory.domains)
    if len(matches) != 1:
        return directory.unresolved(matches)
    domain = matches[0]
    if native := directory.native_result(domain):
        return native
    call = directory.reader(call, domain, revision)
    pins = await _record(call, domain, content_key, revision, status, origin == "google", directory.publications is not None)
    record = {"domain": domain, "content_key": content_key, "approval_status": status, "revision": revision,
              "origin": "google_snapshot" if origin == "google" else "editorial_workspace"}
    if pins is None:
        return {**record, "state": "record_not_found"}
    if citation_index >= len(pins):
        raise ValueError(f"This record version has {len(pins)} citations. Choose an available zero-based index.")
    pin = pins[citation_index]
    embedded = {k: v for k, v in pin.items() if k not in ("workspace_document", "google_document")}
    quote = embedded.get("quote", "")
    if len(quote) > QUOTE_DISPLAY:
        embedded.update(quote=quote[:QUOTE_DISPLAY], quote_truncated=True)
    return {**record, "state": "ready", "citation_index": citation_index, "source_reference_count": len(pins),
            "citation": {**embedded, "origin": record["origin"]}, "document_passage": await _document_match(call, pin)}
