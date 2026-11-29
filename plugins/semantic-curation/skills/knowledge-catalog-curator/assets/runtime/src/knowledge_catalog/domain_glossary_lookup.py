"""Resolve registered glossary labels within an explicitly named and revision-pinned domain."""

import hashlib
import re
import unicodedata
from bisect import bisect_right
from collections import Counter

from .domains import _revision, _string
from .domain_semantics import indexed_document, pin_document_quote


def _label(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _registered_forms(title):
    # Keep the reader contract aligned with the glossary competency checker. Parenthetical
    # senses and unregistered initials are not inferred aliases.
    normalized = unicodedata.normalize("NFKC", title).strip()
    forms = {_label(normalized): "preferred"}
    pair = re.fullmatch(r"([^()]+?)\s+\(([A-Z][A-Z0-9]{1,9})\)", normalized)
    if pair:
        name, initials = pair.groups()
        if "".join(word[0] for word in re.findall(r"[^\W_]+", name)).upper() == initials:
            forms.update({_label(name): "expansion", _label(initials): "initialism"})
            return forms, (name, initials)
    return forms, None


def _document(conn, domain_id, pin, cache):
    if pin not in cache:
        saved = indexed_document(conn, domain_id, *pin, cache)
        document = None
        if saved:
            row, offsets, verified = saved
            document = {
                "verified_digest": verified,
                "url": row["url"],
                "current": bool(row["current"]),
                "passages": {loc: spans[0][1] for loc, spans in offsets.items() if len(spans)==1},
                "ambiguous_locators": {loc for loc, spans in offsets.items() if len(spans)>1},
            }
        cache[pin] = document
    return cache[pin]


def _record_evidence(row, document):
    if not row["source_id"]:
        return "uncited", None
    cite = {k: row[k] for k in ("source_id", "sha256", "locator", "quote")}
    if document is None:
        return "missing_document_version", cite
    cite.update(url=document["url"], source_is_current=document["current"])
    if not document["verified_digest"]:
        return "document_digest_mismatch", cite
    if row["locator"] in document.get("ambiguous_locators",()):
        return "locator_missing_or_ambiguous",cite
    text = document["passages"].get(row["locator"])
    if text is None:
        return "missing_locator", cite
    if not row["quote"] or row["quote"] not in text:
        return "quotation_mismatch", cite
    if not row["description"].strip():
        return "missing_definition", cite
    return "verbatim", cite


def _pair_citation(pair, definition, document):
    # Match a contiguous name/acronym pair; merely finding each spelling would attribute a
    # mapping that the source did not make. Return the original quote when normalization differs.
    name, initials = pair
    full = r"\s+".join(re.escape(word) for word in _label(name).split())
    short = re.escape(_label(initials))
    pattern = re.compile(rf"(?<!\w)(?:{full}\s*\(\s*{short}\s*\)|{short}\s*\(\s*{full}\s*\))(?!\w)")
    passages = document["passages"]
    ref = {k: definition[k] for k in ("source_id", "sha256", "url", "source_is_current")}
    for locator in dict.fromkeys([definition["locator"], *passages]):
        text = passages[locator]
        normalized = unicodedata.normalize("NFKC", text).casefold()
        hit = pattern.search(normalized)
        if hit:
            original = text[hit.start() : hit.end()]
            if unicodedata.normalize("NFKC", original).casefold() != hit.group():
                # A preceding ligature or combining sequence shifts normalized indices.
                # Map the matched boundaries back to original Unicode code points.
                boundaries = range(len(text) + 1)
                def prefix_size(i):
                    return len(unicodedata.normalize("NFKC", text[:i]).casefold())
                start = bisect_right(boundaries,hit.start(),key=prefix_size)-1
                end = bisect_right(boundaries,hit.end(),key=prefix_size)-1
                original = text[start:end]
                if unicodedata.normalize("NFKC",original).casefold()!=hit.group():
                    original = text
            return {**ref, "locator": locator, "quote": original}
    return None


def _navigation(conn, domain_id, revision, term_id, kind, citation, cache):
    witness = {**citation,"domain_id":domain_id,"term_id":term_id,"citation_kind":kind}
    status, proof = pin_document_quote(conn,domain_id,witness,cache,require_unique=True)
    result = {**witness,"domain_revision":revision,"passage_status":status}
    if proof and len(citation["quote"])<=16000:
        result["read_domain_document"] = {**proof["read_domain_document"],"expected_revision":revision}
    elif proof:
        result["passage_status"] = "quotation_exceeds_page_limit"
    return result


def lookup_domain_glossary(store, domain_id, expected_revision, query, offset=0, limit=20, include_historical=False):
    _string(query, "glossary query", 512, required=True)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 40:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 40.")
    form = _label(query)
    candidates, cache = [], {}
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        _revision(domain, expected_revision)
        rows = conn.execute(
            """SELECT i.kind, i.id, i.title, i.description, e.source_id, e.sha256, e.locator, e.quote
               FROM items i LEFT JOIN semantic_evidence e USING(domain_id,kind,id)
               WHERE i.domain_id=? AND i.kind='glossary'""",
            (domain_id,),
        )
        for row in rows:
            forms, pair = _registered_forms(row["title"])
            if form not in forms:
                continue
            pin = (row["source_id"], row["sha256"])
            doc = _document(conn, domain_id, pin, cache) if pin[0] else None
            status, definition_citation = _record_evidence(row, doc)
            alias = None
            if pair:
                pair_citation = (
                    _pair_citation(pair, definition_citation, doc) if status == "verbatim" else None
                )
                alias = {
                    "name": pair[0],
                    "initialism": pair[1],
                    "basis": "cited_pair" if pair_citation else "editorial_label",
                    "citation": _navigation(conn,domain_id,expected_revision,row["id"],"alias",pair_citation,cache)
                    if pair_citation else None,
                }
            if status == "verbatim":
                definition_citation = _navigation(conn,domain_id,expected_revision,row["id"],"definition",definition_citation,cache)
            candidates.append(
                {
                    "domain_id": domain_id,
                    "kind": "glossary",
                    "id": row["id"],
                    "preferred_label": row["title"],
                    "definition": row["description"],
                    "definition_sha256": hashlib.sha256(row["description"].encode("utf-8")).hexdigest(),
                    "matched_form": forms[form],
                    "alias": alias,
                    "definition_status": status,
                    "definition_citation": definition_citation,
                }
            )
        from .domain_glossary_support import glossary_support

        support = glossary_support(conn,domain_id,include_historical=include_historical,require_unique=True,
                                  term_ids={row["id"] for row in candidates})
        for row in candidates:
            row.update(support.get(row["id"],{"supporting_passages":[],"review_issues":[]}))
            for proof in row["supporting_passages"]:
                proof["read_domain_document"]["expected_revision"] = expected_revision
    candidates.sort(
        key=lambda r: (r["definition_status"] != "verbatim", _label(r["preferred_label"]), r["id"])
    )
    counts = Counter(r["definition_status"] for r in candidates)
    verified = counts["verbatim"]
    end = offset + limit
    return {
        "domain_id": domain_id,
        "domain_revision": expected_revision,
        "query": query,
        "resolution": "unmatched" if not verified else "unique" if verified == 1 else "ambiguous",
        "verified_total": verified,
        "total": len(candidates),
        "citation_status_counts": dict(sorted(counts.items())),
        "rows": candidates[offset:end],
        "offset": offset,
        "next_offset": end if end < len(candidates) else None,
    }
