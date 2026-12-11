"""A citation must resolve from its exact domain, approval state and record version."""

import asyncio
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from citations import read_citation
from reader import consumption
from test_reader import ALPHA, BETA, cloud


KEY = "topic/ecology/concept/migration"


class Catalog:
    def __init__(self, paragraphs=None, quotes=None):
        self.paragraphs = paragraphs or [("target", "Birds migrate in autumn and return in spring.")]
        self.text = "\n\n".join(text for _, text in self.paragraphs)
        self.sha = hashlib.sha256(self.text.encode()).hexdigest()
        self.pins = [dict(source_id="manual", sha256=self.sha, locator="target", quote=q)
                     for q in (quotes or ["Birds migrate", "return in spring"])]
        self.row = dict(domain_id="alpha", revision=8, approval_status="approved", is_definition=True,
                        category="concept", label="Migration", content_key=KEY, evidence=self.pins)
        self.local = [dict(key=KEY, category="concept", status="approved", label="Migration",
                           is_definition=True, evidence=self.pins)]
        self.doc_error = None
        self.transform = lambda value: value
        self.calls = []

    async def __call__(self, name, args):
        self.calls.append((name, dict(args)))
        if name == "list_domains":
            return {"domains": [ALPHA, BETA]}
        assert args["domain_id"] == "alpha"
        if name == "read_google_domain_content":
            rows = [self.row] if args.get("content_key", KEY) == KEY and args["status"] == "approved" else []
            page = cloud(*rows)
            return self.transform({**page, "limit": args["limit"], "offset": args["offset"]})
        if name == "review_domain_content":
            rows = [r for r in self.local if r["status"] == args["status"]]
            offset, limit = args["offset"], args["limit"]
            return self.transform(dict(domain_id="alpha", revision=11, total=len(rows), rows=rows[offset:offset+limit],
                                       offset=offset, limit=limit))
        assert name == "read_domain_document" and args["expected_revision"] == 11 and args["sha256"] == self.sha
        if self.doc_error:
            raise RuntimeError(self.doc_error)
        start, limit = args["offset"], args["limit"]
        cursor = 0
        chunks = []
        for locator, text in self.paragraphs:
            lo, hi = max(start, cursor), min(start + limit, cursor + len(text))
            if lo < hi:
                chunks.append(dict(locator=locator, text=text[lo-cursor:hi-cursor], offset=lo))
            cursor += len(text) + 2
        return self.transform(dict(domain_id="alpha", domain_revision=11,
                                   document=dict(source_id="manual", text_length=len(self.text), sha256=self.sha),
                                   passages=chunks, next_offset=start+limit if start + limit < len(self.text) else None))


def read(catalog, **kwargs):
    return asyncio.run(read_citation(catalog, **{"reference": "@alpha", "content_key": KEY, "citation_index": 0,
                        "revision": 8, "status": "approved", "origin": "google", **kwargs}))


def test_selected_quote_from_same_locator_after_first_page():
    quote = "migration " * 55
    lead = "x" * 15940
    cat = Catalog([("target", lead + quote + "and a second citation")], [quote, "second citation"])
    page = asyncio.run(consumption(cat, "@alpha", status="approved"))
    args = page["records"][0]["read_citation"]["arguments"]
    assert args["revision"] == 8 and args["project"] == ALPHA["project"]
    result = asyncio.run(read_citation(cat, **args))
    assert result["citation"]["quote"] == quote and result["citation"]["origin"] == "google_snapshot"
    loc = result["document_passage"]
    assert loc["state"] == "verified" and loc["origin"] == "editorial_workspace" and loc["workspace_revision"] == 11
    assert loc["quote_offset"] == len(lead) and quote in loc["excerpt"] and len(loc["excerpt"]) < len(cat.text)
    assert [args["offset"] for name,args in cat.calls if name == "read_domain_document"] == [0, 16000]
    second = read(cat, citation_index=1)
    assert second["citation"]["quote"] == "second citation"
    assert second["document_passage"]["quote_offset"] == cat.text.index("second citation")


@pytest.mark.parametrize("doc_error,state", [
    ("The specified domain does not contain that document version.", "pinned_version_missing"),
    ("The revision changed. Reopen the domain and try again.", "workspace_revision_changed"),
])
def test_snapshot_quote_survives_missing_document_or_workspace_change(doc_error, state):
    cat = Catalog()
    cat.doc_error = doc_error
    result = read(cat)
    assert result["citation"]["quote"] == cat.pins[0]["quote"] and result["revision"] == 8
    assert result["document_passage"]["state"] == state


def test_reference_substitutions_are_rejected_before_document_read():
    cat = Catalog()
    assert read(cat, project="foreign-project")["state"] == "not_found"
    assert read(cat, status="pending")["state"] == "record_not_found"
    assert read(cat, content_key="topic/ecology/concept/snow")["state"] == "record_not_found"
    with pytest.raises(ValueError, match="different domain or revision"):
        read(cat, revision=7)
    with pytest.raises(ValueError, match="zero-based"):
        read(cat, citation_index=3)
    with pytest.raises(ValueError, match="exact content_key"):
        read(cat, content_key="https://example.test/wiki")
    cat.row["content_key"] = "topic/ecology/concept/snow"
    with pytest.raises(ValueError, match="different record"):
        read(cat)
    assert "read_domain_document" not in [name for name,_ in cat.calls]


def test_permission_and_document_substitution_do_not_look_like_missing_evidence():
    cat = Catalog()
    cat.doc_error = "Permission denied."
    with pytest.raises(RuntimeError, match="Permission denied"):
        read(cat)
    cat.doc_error = None
    cat.transform = lambda page: {**page, "document": {**page["document"], "source_id":"other"}} if "document" in page else page
    with pytest.raises(ValueError, match="different document version or scope"):
        read(cat)


@pytest.mark.parametrize("paragraphs,state", [
    ([("target", "Birds migrate"), ("target", "Birds migrate")], "ambiguous_quotation"),
    ([("target", "Different passage"), ("target", "Birds migrate")], "ambiguous_quotation"),
    ([("target", "Birds migrate"), ("other", "x" * 16000), ("target", "Another sense")],
     "ambiguous_quotation"),
    ([("target", "Birds migrate and Birds migrate")], "ambiguous_quotation"),
    ([("elsewhere", "Birds migrate")], "locator_missing"),
    ([("target", "A different quotation")], "quotation_mismatch"),
])
def test_inexact_matches_never_return_uncited_text(paragraphs, state):
    result = read(Catalog(paragraphs, ["Birds migrate"]))
    assert result["document_passage"]["state"] == state and "excerpt" not in result["document_passage"]
    assert result["citation"]["quote"] == "Birds migrate"


def test_local_record_search_beyond_first_hundred_and_thirteenth_witness():
    cat = Catalog([("target", " ".join(f"mark-{n:03d}" for n in range(16)))], [f"mark-{n:03d}" for n in range(16)])
    cat.local[:0] = [{**deepcopy(cat.local[0]), "key": f"topic/ecology/concept/other-{n}"} for n in range(103)]
    result = read(cat, origin="workspace", revision=11, citation_index=13)
    assert result["source_reference_count"] == 16 and result["document_passage"]["state"] == "verified"
    assert result["citation"]["quote"] == "mark-013" and result["citation"]["origin"] == "editorial_workspace"
    assert [args["offset"] for name,args in cat.calls if name=="review_domain_content"] == [0, 100]
    assert not any(name == "read_google_domain_content" for name,_ in cat.calls)


def test_registered_url_without_quote_remains_a_reference():
    cat = Catalog()
    cat.pins[:] = [{"source_id":"manual","source_url":"https://docs.example/wiki"}]
    result = read(cat)
    assert result["document_passage"] == {"state": "no_pinned_quotation"}
    assert result["citation"]["url"] == "https://docs.example/wiki"
    assert [name for name,_ in cat.calls] == ["list_domains","read_google_domain_content"]


@pytest.mark.parametrize("origin", ["workspace", "google"])
@pytest.mark.parametrize("prefix_size", [1, 14])
def test_default_routes_prefer_a_pinned_quote_without_renumbering_references(origin, prefix_size):
    cat = Catalog()
    cat.pins[:0] = [{"source_id": f"source-{i}", "url": f"https://example.test/book/{i}"}
                    for i in range(prefix_size)]
    cat.pins.insert(prefix_size, {"source_id": "manual", "sha256": cat.sha})
    page = asyncio.run(consumption(cat, "@alpha", origin=origin))
    record, = page["records"]
    assert record["source_references"][0]["url"] == "https://example.test/book/0"
    args = record["read_citation"]["arguments"]
    assert args["citation_index"] == record["read_document"]["arguments"]["citation_index"] == prefix_size + 1
    assert asyncio.run(read_citation(cat, **args))["document_passage"]["state"] == "verified"
    first = asyncio.run(read_citation(cat, **{**args, "citation_index": 0}))
    assert first["document_passage"]["state"] == "no_pinned_quotation"


@pytest.mark.parametrize("tamper", ["context", "later_page", "omission", "origin"])
def test_paged_citation_rejects_changed_capture_even_when_quotation_and_header_match(tamper):
    cat = Catalog([("target", "Birds migrate in autumn."), ("other", "z" * 17000)])

    def alter(page):
        if "document" not in page:
            return page
        if tamper == "origin":
            page["origin"] = "google_snapshot"
        elif tamper == "context":
            part = page["passages"][0]
            part["text"] = part["text"].replace("autumn", "summer")
        elif page["next_offset"] is None:
            if tamper == "omission":
                page["passages"] = []
            else:
                part = page["passages"][0]
                part["text"] = "a" + part["text"][1:]
        return page

    cat.transform = alter
    with pytest.raises(ValueError, match="SHA-256|omitted text|originate"):
        read(cat)


@pytest.mark.parametrize("first_size", [15998, 15999, 16000])
def test_citation_hash_preserves_split_paragraph_separator_and_unicode_offsets(first_size):
    cat = Catalog([("intro", "ñ" * first_size), ("target", "Birds migrate 🌱 in autumn.")])
    result = read(cat)["document_passage"]
    assert result["state"] == "verified" and result["quote_offset"] == first_size + 2
    assert result["excerpt"] == cat.paragraphs[1][1]
