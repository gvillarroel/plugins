"""Find one cited quotation in a digest-verified Google document in one query."""

from urllib.parse import urlsplit

from citations import CONTEXT_CHARS, DOCUMENT_PAGE, QUOTE_DISPLAY
from google_content import DIGEST, DOMAIN_ID, _parameters, _scope


def _context_window(start, length, left, right):
    """Preserve the excerpt selected by the paged reader when its context straddles a page boundary."""
    boundary = ((start + length - 1) // DOCUMENT_PAGE + 1) * DOCUMENT_PAGE
    if right <= boundary:
        return left, right
    # On the next page the reader has retained the quotation length plus one margin.
    # It keeps the longer of the two available excerpts; an equal length keeps the first.
    next_left = max(left, boundary - length - CONTEXT_CHARS)
    return (next_left, right) if right - next_left > boundary - left else (left, boundary)


async def read_witness(api, snapshot, *, source_id=None, sha256=None, locator=None, quote=None):
    if not source_id or not sha256 or not locator or not quote:
        return {"state": "no_pinned_quotation"}
    if (not isinstance(source_id, str) or not DOMAIN_ID.fullmatch(source_id) or not isinstance(sha256, str)
            or not DIGEST.fullmatch(sha256) or not isinstance(locator, str) or not isinstance(quote, str)):
        raise ValueError("The quotation requires a source ID, SHA-256, locator and exact text.")
    scope = _scope(snapshot)
    pinned = {"origin": "google_snapshot", "revision": scope["revision"], "source_id": source_id,
              "sha256": sha256, "locator": locator}
    table = f"{scope['project']}.{snapshot['dataset']}.documents"
    # GoogleSQL INSTR with occurrence 2 includes overlapping matches. The locator filter
    # follows the window sum so that positions remain absolute Unicode character offsets.
    sql = rf"""
        WITH candidate AS (
          SELECT domain_id, revision, source_id, sha256, url, COUNT(*) OVER () AS version_count,
                 ARRAY_LENGTH(passages) AS passage_count,
                 (SELECT COUNT(DISTINCT COLLATE(p.locator, '')) FROM UNNEST(passages) AS p
                  WHERE LENGTH(p.locator) > 0 AND LENGTH(p.text) > 0) AS valid_locators,
                 (SELECT STRING_AGG(p.text, '\n\n' ORDER BY pos)
                  FROM UNNEST(passages) AS p WITH OFFSET AS pos) AS document_text,
                 (SELECT AS STRUCT start_pos, text
                  FROM (SELECT COLLATE(p.locator, '') AS label, COLLATE(p.text, '') AS text,
                               COALESCE(SUM(CHAR_LENGTH(p.text) + 2) OVER (
                                 ORDER BY pos ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS start_pos
                        FROM UNNEST(passages) AS p WITH OFFSET AS pos)
                  WHERE label = @locator LIMIT 1) AS passage
          FROM `{table}`
          WHERE domain_id = @domain_id AND revision = @revision AND source_id = @source_id AND sha256 = @sha256
        ), offsets AS (
          SELECT * EXCEPT(document_text), LOWER(TO_HEX(SHA256(document_text))) AS actual_sha256,
                 CHAR_LENGTH(document_text) AS text_length,
                 INSTR(passage.text, @quote) AS first_pos, INSTR(passage.text, @quote, 1, 2) AS second_pos
          FROM candidate
        )
        SELECT domain_id, revision, source_id, sha256, url, version_count, passage_count, valid_locators,
               actual_sha256, text_length, passage.start_pos AS locator_offset, CHAR_LENGTH(passage.text) AS locator_length,
               first_pos, second_pos,
               IF(first_pos > 0 AND second_pos = 0,
                  SUBSTR(passage.text, GREATEST(1, first_pos - @margin),
                    first_pos - GREATEST(1, first_pos - @margin)
                    + IF(CHAR_LENGTH(@quote) > @display, @display, CHAR_LENGTH(@quote) + @margin)),
                  NULL) AS excerpt
        FROM offsets LIMIT 2"""
    values = {"domain_id": scope["domain_id"], "revision": scope["revision"], "source_id": source_id,
              "sha256": sha256, "locator": locator, "quote": quote, "margin": CONTEXT_CHARS, "display": QUOTE_DISPLAY}
    rows = await api.query(scope["project"], scope["location"], sql, _parameters(values))
    if not rows:
        return {**pinned, "state": "pinned_version_missing"}
    doc = rows[0]
    if (len(rows) != 1 or doc["domain_id"] != scope["domain_id"]
            or type(doc["revision"]) is not int or doc["revision"] != scope["revision"]
            or doc["source_id"] != source_id or doc["sha256"] != sha256 or doc["actual_sha256"] != sha256
            or type(doc["version_count"]) is not int or doc["version_count"] != 1
            or type(doc["passage_count"]) is not int or doc["passage_count"] < 1
            or type(doc["valid_locators"]) is not int or doc["valid_locators"] != doc["passage_count"]
            or type(doc["text_length"]) is not int or doc["text_length"] <= 0):
        raise ValueError("The Google document scope, passage identity or SHA-256 differs from the pinned version.")
    url = urlsplit(doc["url"])
    if url.scheme != "https" or not url.hostname:
        raise ValueError("The Google document does not identify a captured HTTPS source.")
    pinned["document_table"] = scope["dataset"] + "/tables/documents"
    start, size = doc["locator_offset"], doc["locator_length"]
    first, second = doc["first_pos"], doc["second_pos"]
    if start is None and size is None and first is None and second is None and doc["excerpt"] is None:
        return {**pinned, "state": "locator_missing"}
    if (type(start) is not int or type(size) is not int or not 0 <= start < start + size <= doc["text_length"]
            or type(first) is not int or type(second) is not int or min(first, second) < 0):
        raise ValueError("BigQuery returned an inconsistent quotation locator or offset.")
    if not first and not second and doc["excerpt"] is None:
        return {**pinned, "state": "quotation_mismatch"}
    length = len(quote)
    if first < 1 or first + length - 1 > size:
        raise ValueError("BigQuery returned a quotation outside its cited locator.")
    if second:
        if second <= first or second + length - 1 > size or doc["excerpt"] is not None:
            raise ValueError("BigQuery returned inconsistent duplicate quotation positions.")
        return {**pinned, "state": "ambiguous_quotation"}
    position = start + first - 1
    left = max(start, position - CONTEXT_CHARS)
    right = min(start + size, position + (QUOTE_DISPLAY if length > QUOTE_DISPLAY else length + CONTEXT_CHARS))
    excerpt = doc["excerpt"]
    if (not isinstance(excerpt, str) or len(excerpt) != right - left
            or not excerpt.startswith(quote[:QUOTE_DISPLAY], position-left)):
        raise ValueError("The returned excerpt does not contain the exact pinned quotation.")
    begin, end = _context_window(position, length, left, right)
    return {**pinned, "state": "verified", "quote_offset": position, "quote_length": length,
            "excerpt_offset": begin, "excerpt": excerpt[begin-left:end-left]}
