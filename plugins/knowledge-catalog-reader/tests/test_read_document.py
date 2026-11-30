import asyncio
import hashlib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from documents import read_record_document
from test_citations import Catalog, KEY
from test_reader import ALPHA, BETA


def read(cat, **changes):
    arguments = dict(reference="@alpha", content_key=KEY, citation_index=0, revision=8, status="approved", origin="google")
    return asyncio.run(read_record_document(cat, **{**arguments, **changes}))


def test_native_link_pages_unicode_and_exact_sha_with_repeated_citations():
    paragraphs = [("target", "📚👩🏽‍💻漢字" * 701), ("other", "鳥e\u0301" * 29)]
    cat = Catalog(paragraphs, ["📚", "👩🏽‍💻"])
    page = read(cat, limit=4000)
    pages = [page]
    assert page["document"]["origin"] == "editorial_workspace" and page["document"]["revision"] == 11
    assert page["origin"] == "google_snapshot" and page["revision"] == 8
    while page["next_page"]:
        next_page = page["next_page"]
        assert next_page["tool"] == "read_catalog_document" and next_page["server"] == "knowledge-catalog-reader"
        args = next_page["arguments"]
        assert args["reference"] == "kc-domain://catalog/alpha" and args["project"] == ALPHA["project"]
        assert args["status"] == "approved" and args["revision"] == 8 and args["citation_index"] == 0
        page = asyncio.run(read_record_document(cat, **args))
        pages.append(page)
    text = "".join(p["text"] for p in pages)
    assert len(pages) > 1 and text == cat.text and hashlib.sha256(text.encode()).hexdigest() == cat.sha
    assert {p["document"]["document_id"] for p in pages} == {read(cat, citation_index=1)["document"]["document_id"]}
    assert pages[-1]["next_offset"] is None and max(p["offset"] for p in pages) >= 4000
    for p in pages:
        for r in p["passages"]:
            begin = r["offset"] - p["offset"]
            assert p["text"][begin:begin+r["length"]] == text[r["offset"]:r["offset"]+r["length"]]


def test_document_origin_when_workspace_approval_and_all_page_boundaries():
    cat = Catalog([("a", "a📚"), ("b", "b🎥"), ("c", "c")])
    for start in range(len(cat.text) + 1):
        for limit in (1, 2, 3, 4, 16000):
            page = read(cat, revision=11, origin="workspace", offset=start, limit=limit)
            assert page["text"] == cat.text[start:start+limit]
            assert page["document"]["origin"] == page["origin"] == "editorial_workspace"
    with pytest.raises(ValueError, match="end"):
        read(cat, offset=len(cat.text) + 1)


def test_direct_snapshot_uses_published_revision_and_table_on_every_page():
    cat = Catalog([("target", "🧩" * 5000), ("b", "archived source")], ["🧩", "source"])
    native = {**ALPHA, "revision": 8}
    snap = dict(id="alpha", revision=8, project=native["project"], location=native["location"])
    table = "//bigquery.googleapis.com/projects/alpha-project/datasets/kc_alpha_r8_test/tables/documents"
    async def direct(name, args):
        if name == "list_domains":
            return {"domains": [native], "_google_publications": {(native["project"], native["location"], "alpha"): {8: snap}}}
        assert args["_google_snapshot"] is snap and args["expected_revision"] == 8
        if name == "read_domain_document":
            page = await cat(name, {**args, "expected_revision": 11})
            return {**page, "document_table": table, "origin": "google_snapshot", "domain_revision": 8}
        return await cat(name, args)
    first = read(direct)
    second = asyncio.run(read_record_document(direct, **first["next_page"]["arguments"]))
    assert first["document"]["origin"] == second["origin"] == "google_snapshot"
    assert first["document"]["revision"] == second["revision"] == 8
    assert first["text"] + second["text"] == cat.text and second["offset"] == 4000
    assert second["document"]["document_table"] == table
    assert "/projects/alpha-project/locations/us-east1/domains/alpha" in first["next_page"]["arguments"]["reference"]
    assert first["document"]["document_id"] == read(direct, citation_index=1)["document"]["document_id"]


def test_wrong_approval_project_revision_index_and_unknown_content_do_not_read_any_document():
    cat = Catalog()
    assert read(cat, project="bravo-project")["state"] == "not_found"
    assert read(cat, status="pending")["state"] == "record_not_found"
    assert read(cat, content_key="topic/ecology/concept/other")["state"] == "record_not_found"
    with pytest.raises(ValueError, match="different domain or revision"):
        read(cat, revision=9)
    with pytest.raises(ValueError, match="revision"):
        read(cat, revision=8, origin="workspace")
    with pytest.raises(ValueError, match="zero-based"):
        read(cat, citation_index=5)
    with pytest.raises(ValueError, match="exact content_key"):
        read(cat, content_key="https://external.example")
    assert all(tool != "read_domain_document" for tool, _ in cat.calls)


def test_url_only_pin_and_source_without_digest_do_not_fetch_anything():
    cat = Catalog()
    cat.row["evidence"] = [dict(url="https://example.test/curated.pdf"), dict(source_id="manual")]
    url_only = read(cat)
    assert url_only["state"] == "url_only" and url_only["citation"]["url"] == "https://example.test/curated.pdf"
    assert read(cat, citation_index=1)["state"] == "no_pinned_document"
    assert all(tool != "read_domain_document" for tool, _ in cat.calls)


def test_versions_of_one_record_read_only_the_source_authorized_in_their_state():
    approved = Catalog([("target", "Approved original")])
    pending = Catalog([("target", "Proposed replacement")])
    async def versions(name, args):
        if name == "read_google_domain_content" and args["status"] == "pending":
            page = await pending(name, {**args, "status": "approved"})
            return {**page, "rows": [{**row, "approval_status": "pending"} for row in page["rows"]]}
        if name == "read_domain_document" and args["sha256"] == pending.sha:
            return await pending(name, args)
        return await approved(name, args)
    for status, cat in [("approved", approved), ("pending", pending)]:
        page = read(versions, status=status, limit=9)
        continuation = page["next_page"]["arguments"]
        assert continuation["status"] == page["approval_status"] == status
        remainder = asyncio.run(read_record_document(versions, **{**continuation, "limit": 48}))
        assert page["text"] + remainder["text"] == cat.text
        assert page["document"]["sha256"] == remainder["document"]["sha256"] == cat.sha


@pytest.mark.parametrize("message,state", [
    ("The specified domain does not contain that document version.", "pinned_version_missing"),
    ("The revision changed. Reopen the domain and try again.", "workspace_revision_changed"),
])
def test_snapshot_record_metadata_survives_missing_capture(message, state):
    cat = Catalog()
    cat.doc_error = message
    result = read(cat)
    assert result["state"] == state and "text" not in result
    assert result["document"]["sha256"] == cat.sha and result["origin"] == "google_snapshot"
    assert result["document"]["origin"] == "editorial_workspace"


@pytest.mark.parametrize("malformed", ["digest", "source", "domain", "revision", "range", "continuation", "content",
                                       "gap", "origin", "first", "last"])
def test_mismatched_response_is_not_returned(malformed):
    cat = Catalog()
    def tamper(page):
        if "passages" not in page:
            return page
        if malformed in ("digest", "source"):
            page["document"]["sha256" if malformed == "digest" else "source_id"] = "wrong"
        if malformed in ("domain", "revision"):
            page["domain_id" if malformed == "domain" else "domain_revision"] = "wrong"
        if malformed == "range":
            page["passages"][0]["offset"] = -1
        if malformed == "continuation":
            page["next_offset"] = 8000
        if malformed == "content":
            part = page["passages"][0]
            part["text"] = "x" * len(part["text"])
        if malformed == "gap":
            page["passages"] = []
        if malformed == "origin":
            page["origin"] = "google_snapshot"
        if malformed == "first":
            part = page["passages"][0]
            part.update(offset=1, text=part["text"][1:])
        if malformed == "last":
            page["passages"][-1]["text"] = page["passages"][-1]["text"][:-1]
        return page
    cat.transform = tamper
    with pytest.raises(ValueError):
        read(cat)


def test_iam_is_not_reported_as_an_absent_document():
    cat = Catalog()
    cat.doc_error = "Permission denied."
    with pytest.raises(RuntimeError, match="Permission denied"):
        read(cat)


@pytest.mark.parametrize("change", [{"offset": -1}, {"offset": True}, {"offset": 2**63},
                                    {"limit": 0}, {"limit": 16001}, {"limit": 3.5}])
def test_invalid_page_bounds_fail_before_any_catalog_lookup(change):
    cat = Catalog()
    with pytest.raises(ValueError, match="page size"):
        read(cat, **change)
    assert not cat.calls


def test_same_name_across_projects_returns_choices_without_opening_documents():
    async def ambiguous(name, args):
        assert name == "list_domains"
        return {"_google_publications": {}, "domains": [ALPHA, {**BETA, "id":"alpha"}]}
    result = read(ambiguous)
    assert result["state"] == "ambiguous" and len(result["choices"]) == 2
