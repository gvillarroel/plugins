"""Read Unicode pages of the exact captured source authorized by an editorial record."""

import hashlib

from citations import DOCUMENT_PAGE, _document_page, select_citation
from reader import _publication_args, _tool


async def read_record_document(call, reference, content_key, citation_index, revision, status, origin,
                               project=None, offset=0, limit=4000, expected_publication=None):
    """Resolve a record citation on every page. A URL, path or standalone source ID cannot authorize a read."""
    if (type(limit) is not int or not 1 <= limit <= DOCUMENT_PAGE or type(offset) is not int
            or not 0 <= offset <= 2**63 - 1 - limit):
        raise ValueError(f"Use a nonnegative character offset and a page size between 1 and {DOCUMENT_PAGE}.")
    record, scoped_read, pin = await select_citation(call, reference, content_key, citation_index,
                                                     revision, status, origin, project, expected_publication)
    if pin is None:
        return record
    direct = "google_document" in pin
    args = pin.get("google_document") if direct else (pin.get("workspace_document") or {}).get("arguments")
    record["citation"] = {key: pin[key] for key in ("source_id", "source_title", "locator", "reference", "url",
                                                    "access_instructions") if key in pin}
    if not args:
        address = pin.get("url") or pin.get("reference")
        state = "no_pinned_document"
        if address:
            state = "url_only" if address.lower().startswith(("https://", "http://")) else "reference_only"
        return {**record, "state": state}

    domain = record["domain"]
    document_origin = "google_snapshot" if direct else "editorial_workspace"
    source_id, sha = args["source_id"], args["sha256"]
    identity = "/".join((document_origin, domain.get("project") or "-", domain.get("location") or "-",
                         domain["id"], source_id, sha))
    doc = {"origin": document_origin, "revision": args["expected_revision"], "document_id": identity,
           "source_id": source_id, "sha256": sha}
    try:
        page = await scoped_read("read_domain_document", {**args, "offset": offset, "limit": limit})
    except RuntimeError as exc:
        state = {"The specified domain does not contain that document version.": "pinned_version_missing",
                 "The revision changed. Reopen the domain and try again.": "workspace_revision_changed"}.get(str(exc))
        if state is None:
            raise
        return {**record, "state": state, "document": doc}

    length, text, ranges = _document_page(page, args, offset, None, limit=limit, direct=direct)
    if offset == 0 and len(text) == length and hashlib.sha256(text.encode("utf-8")).hexdigest() != sha:
        raise ValueError("The captured document text differs from the citation's SHA-256.")
    header = page["document"]
    doc.update({k: header[k] for k in ("title", "url", "fetched_at", "language", "passage_count") if k in header})
    doc["text_length"] = length
    if direct:
        doc["document_table"] = page["document_table"]
    next_offset = page["next_offset"]
    next_page = None
    if next_offset is not None:
        continuation = dict(reference=domain["reference"], content_key=content_key, citation_index=citation_index,
                            revision=revision, status=status, origin=origin, limit=limit, offset=next_offset,
                            **_publication_args(domain, revision))
        if domain.get("project"):
            continuation["project"] = domain["project"]
        next_page = _tool("read_catalog_document", continuation, server="knowledge-catalog-reader")
    return {**record, "document": doc, "text": text, "offset": offset, "limit": limit,
            "passages": ranges, "next_offset": next_offset, "next_page": next_page}
