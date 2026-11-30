"""Exercise the portable BigQuery target against a table with mixed domains and approval states."""

import asyncio
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from reader import _google_targets, consumption


PROJECT = "example-project"
DOMAIN = {"id": "test-domain", "project": PROJECT, "location": "europe-west1"}
PARENT = f"projects/{PROJECT}/locations/europe-west1"
SNAPSHOT = {"project": PROJECT, "location": "europe-west1", "revision": 7, "origin": "verified_bigquery_table",
            "dataset": f"//bigquery.googleapis.com/projects/{PROJECT}/datasets/kc_test_domain_r7_012345abcdef",
            "table": "editorial_content_v1"}
OPTIONS = {"status": "approved", "kind": "all", "limit": 25, "offset": 0}


def targets(mode="entry_group", args=OPTIONS, **updates):
    identity = ({"entry_group": PARENT + "/entryGroups/edition", "entry_group_uid": "eg"}
                if mode == "entry_group" else
                {"binding": PARENT + "/dataDomains/editorial", "uid": "dd",
                 "assignment": PARENT + "/dataDomains/editorial/bindings/dataset-0123456789abcdef01234567"})
    return _google_targets({**SNAPSHOT, **identity, "scope_mode": mode, **updates}, DOMAIN, args)


@pytest.mark.parametrize("mode", ["entry_group", "data_domain"])
def test_clients_have_the_same_resource_and_named_types(mode):
    result = targets(mode, {**OPTIONS, "kind": "source"})
    bq = result["bigquery"]
    assert bq["use_query_cache"] is False
    table = bq["table_reference"]
    assert bq["table"] == ".".join(table[k] for k in ("projectId", "datasetId", "tableId"))
    assert bq["resource"] == f"//bigquery.googleapis.com/projects/{PROJECT}/datasets/{table['datasetId']}/tables/{table['tableId']}"
    assert bq["location"] == DOMAIN["location"] and result["catalog"]["scope_mode"] == mode
    assert bq["query_endpoint"] == f"https://bigquery.googleapis.com/bigquery/v2/projects/{PROJECT}/queries"
    assert f"d={table['datasetId']}&t={table['tableId']}&page=table" in bq["console_url"]
    types = {p["name"]: p["parameterType"]["type"] for p in bq["query_parameters"]}
    assert types == {"domain_id": "STRING", "revision": "INT64", "status": "STRING", "kind": "STRING",
                     "limit": "INT64", "offset": "INT64"}
    assert {p["name"]: p["parameterValue"]["value"] for p in bq["query_parameters"]} == {
        k: str(v) for k, v in bq["parameters"].items()}


@pytest.mark.parametrize(("status", "kind", "limit", "offset", "expected"), [
    ("approved", "all", 3, 0, [("a", "approved"), ("b", "approved")]),
    ("all", "definition", 3, 0, [("b", "approved"), ("b", "pending")]),
    ("pending", "context", 2, 0, [("a", "pending")]),
    ("all", "all", 2, 1, [("a", "pending"), ("b", "approved")]),
    ("pending", "source", 3, 0, []),
])
def test_sql_page_keeps_the_version_approval_and_order(status, kind, limit, offset, expected):
    bq = targets(args={"status": status, "kind": kind, "limit": limit, "offset": offset})["bigquery"]
    name = bq["table"]
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute(f'CREATE TABLE "{name}" (domain_id,revision,content_key,category,label,approval_status,change,'
                   'value_json,content_sha256,approved_revision,description,is_definition,is_context)')
        for did, rev, key, category, state in [
            ("aliased-domain", 7, "z", "source", "approved"), ("test-domain", 8, "y", "source", "approved"),
            ("test-domain", 7, "b", "glossary", "pending"), ("test-domain", 7, "a", "context", "pending"),
            ("test-domain", 7, "b", "glossary", "approved"), ("test-domain", 7, "a", "context", "approved"),
        ]:
            db.execute(f'INSERT INTO "{name}" (domain_id,revision,content_key,category,approval_status,'
                       'is_definition,is_context) VALUES (?,?,?,?,?,?,?)',
                       (did, rev, key, category, state, category == "glossary", category == "context"))
        rows = list(db.execute(bq["sql"], bq["parameters"]))
    assert [(r["content_key"], r["approval_status"]) for r in rows] == expected
    assert all((r["domain_id"], r["revision"]) == ("test-domain", 7) for r in rows)


@pytest.mark.parametrize("wrong", ["kc_other_r7_012345abcdef", "kc_test_domain_r8_012345abcdef", "any_table"])
def test_same_project_foreign_dataset_is_rejected(wrong):
    dataset = f"//bigquery.googleapis.com/projects/{PROJECT}/datasets/{wrong}"
    with pytest.raises(ValueError, match="outside the selected domain"):
        targets(dataset=dataset)


def test_google_rejects_out_of_range_bigquery_page():
    with pytest.raises(ValueError, match="INT64"):
        targets(args={**OPTIONS, "offset": 2**63})


def test_auto_preserves_google_permission_denial_and_never_offers_workspace_rows():
    calls = []
    async def read(tool, args):
        calls.append(tool)
        if tool == "list_domains":
            return {"domains": [{**DOMAIN, "title": "Test domain", "revision": 7}]}
        raise RuntimeError("403 access denied on the verified BigQuery snapshot")
    with pytest.raises(RuntimeError, match="403 access denied"):
        asyncio.run(consumption(read, "@test-domain"))
    assert calls == ["list_domains", "read_google_domain_content"]
