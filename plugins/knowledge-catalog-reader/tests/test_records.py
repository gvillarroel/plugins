import asyncio
import json
from hashlib import sha256
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from records import read_catalog_value
from test_reader import ALPHA, KEY, SHA, SOURCE, book, cloud


class Catalog:
    def __init__(self, row):
        self.row = row
        self.calls = []

    async def __call__(self, name, args):
        self.calls.append((name, args))
        if name == "list_domains":
            return {"domains": [ALPHA]}
        assert name == "read_google_domain_content"
        assert args["content_key"] == KEY and args["expected_revision"] == 8
        rows = [self.row] if self.row and self.row["approval_status"] == args["status"] else []
        return {**cloud(*rows), "limit": 1}


def call(row, **kwargs):
    return asyncio.run(read_catalog_value(Catalog(row), **{"reference": "@alpha", "content_key": KEY,
                       "revision": 8, "status": "approved", **kwargs}))


def checksum(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def test_full_record_returns_exact_original_and_version():
    value = [{**SOURCE, "description": "Lecture d’un document éditorial 📚."}, []]
    row = {**book(), "description": "Original source", "value": value, "content_sha256": checksum(value)}
    result = call(row)
    assert (result["value"], result["content_sha256"], result["value_state"]) == (value, checksum(value), "available")
    assert result["description"] == "Original source" and result["domain"]["id"] == ALPHA["id"]
    assert result["storage"]["table"].endswith("/tables/editorial_content_v1")
    assert result["storage"]["catalog"]["entry_group_uid"] == "group-uid"
    params = result["storage"]["query"]["query_parameters"]
    assert {p["name"]: p["parameterValue"]["value"] for p in params}["content_key"] == KEY
    assert call(row, status="pending")["state"] == "record_not_found"


def test_digest_only_and_approved_removal_are_distinguishable():
    approved = {**book(), "value": None, "content_sha256": SHA}
    assert call(approved)["value_state"] == "digest_only"
    deleted = {**book("pending", change="deleted"), "value": None, "content_sha256": None}
    assert call(deleted, status="pending")["value_state"] == "deleted"
    with pytest.raises(ValueError, match="deletion"):
        call({**deleted, "value": ["foreign"]}, status="pending")


def test_value_cannot_come_from_a_different_domain_even_if_it_matches_hash():
    row = {**book(), "value": [{**SOURCE, "domain_id": "another"}, []]}
    with pytest.raises(ValueError, match="different record"):
        call({**row, "content_sha256": checksum(row["value"])})
    with pytest.raises(ValueError, match="SHA-256"):
        call({**book(), "content_sha256": SHA})
    with pytest.raises(ValueError, match="published"):
        call(row, origin="workspace")


@pytest.mark.parametrize(("path", "expected"), [
    ("/0/description", "Résumé 📚"), ("/0/a~1b/~0", None), ("/0/", False),
    ("/0/~01", "literal"), ("/0/01", 0), ("/0/a~1b", {"~":None}),
    ("/1", []), ("/0/数字", [True, ""]), ("/0/数字/1", ""),
])
def test_pointer_selects_exact_unicode_keys_arrays_and_empty_values(path, expected):
    value = [{**SOURCE, "description":"Résumé 📚", "a/b":{"~":None}, "":False, "~1":"literal",
              "01":0, "数字":[True,""]}, []]
    row = {**book(), "value":value, "content_sha256":checksum(value)}
    catalog = Catalog(row)
    result = asyncio.run(read_catalog_value(catalog, "@alpha", KEY, 8, "approved", value_path=path))
    assert (result["value"], result["value_path_state"], result["value_path"]) == (expected, "resolved", path)
    assert result["content_sha256"] == checksum(value)
    assert [name for name, _ in catalog.calls] == ["list_domains", "read_google_domain_content"]
    assert catalog.calls[1][1]["limit"] == 1 and catalog.calls[1][1]["status"] == "approved"
    full = call(row)
    assert "value_path" not in full and "value_path_state" not in full
    assert {k:v for k,v in result.items() if k not in ("value_path","value_path_state","value")} == {
        k:v for k,v in full.items() if k != "value"}
    assert call(row, value_path="")["value"] == value


@pytest.mark.parametrize("path", ["/2", "/-", "/00", "/0/missing", "/0/id/0", "/١", "/" + "9" * 5000])
def test_unresolved_pointer_is_distinct_from_a_stored_null(path):
    value = [SOURCE, []]
    result = call({**book(), "value":value, "content_sha256":checksum(value)}, value_path=path)
    assert result["state"] == "ready" and result["value_state"] == "available"
    assert result["value_path_state"] == "not_found" and result["value"] is None


@pytest.mark.parametrize("path", ["fragment", "#/0", "/~2", "/~", 0])
def test_pointer_syntax_is_checked_before_reading_the_catalog(path):
    catalog = Catalog(None)
    with pytest.raises(ValueError, match="JSON Pointer"):
        asyncio.run(read_catalog_value(catalog, "@alpha", KEY, 8, "approved", value_path=path))
    assert not catalog.calls


def test_pointer_cannot_bypass_digest_ownership_or_approval():
    value = [{**SOURCE, "domain_id":"other"}, []]
    with pytest.raises(ValueError, match="different record"):
        call({**book(), "value":value, "content_sha256":checksum(value)}, value_path="/1")
    with pytest.raises(ValueError, match="SHA-256"):
        call({**book(), "value":value, "content_sha256":SHA}, value_path="/1")
    digest = {**book(), "value":None, "content_sha256":SHA}
    result = call(digest, value_path="/0/id")
    assert (result["value_path_state"],result["value_state"],result["content_sha256"]) == ("unavailable","digest_only",SHA)
    deleted = {**book("pending", change="deleted"), "value":None, "content_sha256":None}
    result = call(deleted, status="pending", value_path="/0/id")
    assert (result["value_path_state"],result["value_state"]) == ("unavailable","deleted")
    assert call(deleted, status="approved", value_path="/0/id")["state"] == "record_not_found"
