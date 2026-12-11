import asyncio
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIClient, GoogleAPIError


PROJECT, REGION, JOB = "reader-sample", "us-east1", "report_query_1"
REF = {"projectId":PROJECT,"location":REGION,"jobId":JOB}
SCHEMA = {"fields":[{"name":"name","type":"STRING"}]}
DIAGNOSTIC = {"reason":"stopped","message":"User requested cancellation."}


def read(*responses):
    calls = []
    def handle(request):
        calls.append(request)
        status, body = responses[len(calls)-1]
        return httpx.Response(status, json=body)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            return await GoogleAPIClient(http,cli=AsyncMock(return_value="current")).query(PROJECT,REGION,"SELECT 1",[])
    return calls,run()


def page(rows, **values):
    return {"jobReference":REF, "jobComplete":True, "schema":SCHEMA, "rows":[{"f":[{"v":v}]} for v in rows], **values}


def test_all_pages_reconcile_with_the_uint64_row_total_and_stable_column_layout():
    calls, coro = read((200,page(["a","b"],totalRows="4",pageToken="remaining")),
                       (200,page(["c","d"],totalRows="4",schema={"fields":[{**SCHEMA["fields"][0],"mode":"NULLABLE","description":"field"}]})))
    assert asyncio.run(coro)==[{"name":x} for x in "abcd"] and len(calls)==2


@pytest.mark.parametrize("kind,value", [
    ("BOOL", 1), ("BOOLEAN", 0.0), ("INT64", True), ("INTEGER", 1.75),
    ("INT64", "1_000"), ("INTEGER", str(2**63)), ("INT64", -2**63 - 1),
])
def test_invalid_scalars_cannot_change_editorial_flags_or_counts(kind, value):
    schema = {"fields": [{"name": "value", "type": kind}]}
    _, coro = read((200, page([value], schema=schema)))
    with pytest.raises(ValueError, match="invalid"):
        asyncio.run(coro)


def test_nested_fields_preserve_int64_boundaries_nulls_and_boolean_values():
    fields = [{"name": "revision", "type": "INT64"}, {"name": "signed", "type": "INTEGER"},
              {"name": "flags", "type": "BOOL", "mode": "REPEATED"}]
    schema = {"fields": [{"name": "entry", "type": "RECORD", "fields": fields}]}
    row = {"f": [{"v": str(2**63 - 1)}, {"v": -2**63}, {"v": [{"v": "false"}, {"v": True}]}]}
    _, coro = read((200, page([row, None], schema=schema)))
    assert asyncio.run(coro) == [{"entry": {"revision": 2**63 - 1, "signed": -2**63,
                                            "flags": [False, True]}}, {"entry": None}]


@pytest.mark.parametrize("broken", [
    {"schema": {"fields": []}}, {"schema": []}, {"rows": None}, {"rows": [{"f": [{}]}]},
    {"rows": [{"f": None}]}, {"rows": "missing"}, {"schema": {"fields": "name"}},
])
def test_malformed_continuation_is_a_query_error_even_when_an_earlier_schema_exists(broken):
    _, coro = read((200, page(["a"], pageToken="remaining")), (200, {**page(["b"]), **broken}))
    with pytest.raises(ValueError, match="BigQuery"):
        asyncio.run(coro)


@pytest.mark.parametrize("last,match", [
    (page(["b"], totalRows="3"), "delivered 2 rows"),
    (page(["b"], totalRows="4"), "inconsistent totalRows"),
    (page(["b","c","d"], totalRows="3"), "delivered 4 rows"),
    (page(["b","c"], totalRows="-1"), "inconsistent totalRows"),
    (page(["b","c"], totalRows=True), "inconsistent totalRows"),
    (page(["b","c"], totalRows=str(2**64)), "inconsistent totalRows"),
    (page(["b","c"], schema={"fields":[{"name":"classification","type":"STRING"}]}), "changed the column schema"),
    (page(["b","c"], schema={"fields":[{"name":"name","type":"INTEGER"}]}), "changed the column schema"),
    (page(["b","c"], jobComplete="false"), "invalid query completion"),
    (page(["b","c"], pageToken={"unexpected":"value"}), "invalid query continuation"),
])
def test_inconsistent_terminal_page_never_returns_partial_records(last,match):
    _, coro = read((200,page(["a"],totalRows="3",pageToken="remaining")),(200,last))
    with pytest.raises(ValueError,match=match):
        asyncio.run(coro)


@pytest.mark.parametrize("failed,expected", [(True,"stopped"),(False,None)])
def test_ambiguous_terminal_diagnostics_use_the_exact_jobs_get_error_result(failed,expected):
    status={"state":"DONE"}
    if failed: status["errorResult"]=DIAGNOSTIC
    calls,coro=read((200,{"jobComplete":False,"jobReference":REF,"errors":[DIAGNOSTIC]}),
                    (200,{"jobComplete":True,"jobReference":REF}),
                    (200,{"jobReference":REF,"status":status}))
    if expected:
        with pytest.raises(GoogleAPIError) as err: asyncio.run(coro)
        assert err.value.reason==expected and JOB in str(err.value) and "User requested cancellation" in str(err.value)
    else:
        assert asyncio.run(coro)==[]
    assert calls[-1].method=="GET" and calls[-1].url.path.endswith("/jobs/"+JOB)
    assert calls[-1].url.params==httpx.QueryParams(location=REGION,fields="jobReference,status(state,errorResult)")


def test_completed_warning_with_successful_query_schema_and_total_needs_no_other_access():
    calls, coro=read((200,page([],totalRows="0",errors=[{"reason":"warning","message":"Informational."}])))
    assert asyncio.run(coro)==[] and len(calls)==1


def test_explicit_query_cancellation_preserves_the_http_status_and_reason():
    calls,coro=read((499,{"error":{"errors":[DIAGNOSTIC],"message":DIAGNOSTIC["message"]}}))
    with pytest.raises(GoogleAPIError) as err: asyncio.run(coro)
    assert (err.value.status,err.value.reason)==(499,"stopped") and len(calls)==1


@pytest.mark.parametrize("status,details,match", [
    (200,{"jobReference":{**REF,"jobId":"sibling"},"status":{"state":"DONE"}}, "different job"),
    (200,{"jobReference":REF,"status":{"state":"RUNNING"}}, "did not confirm"),
    (403,{"error":{"status":"PERMISSION_DENIED","message":"No job metadata."}}, "PERMISSION_DENIED"),
])
def test_unverifiable_terminal_status_never_becomes_an_empty_result(status,details,match):
    _,coro=read((200,{"jobComplete":True,"jobReference":REF,"errors":[DIAGNOSTIC]}),(status,details))
    with pytest.raises((GoogleAPIError,ValueError),match=match): asyncio.run(coro)
