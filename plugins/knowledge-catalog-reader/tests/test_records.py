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
