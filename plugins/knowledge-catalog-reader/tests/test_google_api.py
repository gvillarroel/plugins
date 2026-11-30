import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIClient, GoogleAPIError


URL = "https://dataplex.googleapis.com/v1/projects/reader-sample/locations/us-central1/entryGroups"


def test_gcloud_credential_refreshes_once_and_is_shared(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLOUD_QUOTA_PROJECT", raising=False)
    async def run():
        cli = AsyncMock(side_effect=["first", "second"])
        seen = []
        async def handle(request):
            seen.append(request.headers["authorization"])
            assert "x-goog-user-project" not in request.headers
            await asyncio.sleep(0)
            return httpx.Response(401 if request.headers["authorization"] == "Bearer first" else 200, json={})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=cli)
            await asyncio.gather(*(api.get(URL) for _ in range(4)))
            await api.get(URL)
            assert seen.count("Bearer second") == 5 and cli.await_count == 2
            assert all(call.args == ("auth", "print-access-token") for call in cli.await_args_list)
    asyncio.run(run())


@pytest.mark.parametrize("target", ["http://dataplex.googleapis.com/v1/x", "https://other.example/v1/x",
                                    "https://dataplex.googleapis.com@other.example/v1/x"])
def test_misrouted_credential_is_rejected_before_auth(target):
    api = GoogleAPIClient(None, cli=AsyncMock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="resource"):
        asyncio.run(api.get(target))


def test_service_and_quota_permission_are_returned_without_a_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "quota-project")
    async def run():
        def handle(request):
            assert request.headers["x-goog-user-project"] == "quota-project"
            return httpx.Response(403, json={"error": {"message": "Request denied for Bearer ya29.sensitive",
                "details": [{"reason": "USER_PROJECT_DENIED"}]}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            with pytest.raises(GoogleAPIError) as failure:
                await GoogleAPIClient(http, cli=AsyncMock(return_value="ya29.sensitive")).get(URL)
            assert (failure.value.status, failure.value.reason) == (403, "USER_PROJECT_DENIED")
            assert "sensitive" not in str(failure.value)
    asyncio.run(run())


def test_queries_poll_decode_and_continue_in_original_location(monkeypatch):
    monkeypatch.setenv("KC_READER_QUERY_PROJECT", "reader-billing")
    async def run():
        calls = []
        job = {"projectId": "reader-billing", "jobId": "unit-one", "location": "us-central1"}
        def handle(request):
            calls.append(request)
            if len(calls) == 1:
                body = json.loads(request.content)
                assert request.method == "POST" and request.url.path.endswith("/reader-billing/queries")
                assert body["parameterMode"] == "NAMED" and body["location"] == job["location"]
                return httpx.Response(200, json={"jobComplete": False, "jobReference": job})
            assert request.method == "GET" and request.url.path.endswith("/queries/unit-one")
            assert request.url.params["location"] == "us-central1"
            row = {"jobComplete": True, "rows": [{"f": [{"v": "2"}, {"v": "false"}]}]}
            if len(calls) == 2:
                row.update(schema={"fields": [{"name": "total", "type": "INTEGER"}, {"name": "flag", "type": "BOOL"}]},
                           pageToken="another-page")
            else:
                assert request.url.params["pageToken"] == "another-page"
            return httpx.Response(200, json=row)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            rows = await GoogleAPIClient(http, cli=AsyncMock(return_value="token")).query(
                "source-project", "us-central1", "SELECT 2 AS total, false AS flag", [])
            assert rows == [{"total": 2, "flag": False}] * 2
    asyncio.run(run())


@pytest.mark.parametrize("sql", ["DELETE FROM records WHERE TRUE", "SELECT 2; UPDATE t SET q=2"])
def test_operations_outside_reader_scope_do_not_acquire_credentials(sql):
    api = GoogleAPIClient(None, cli=AsyncMock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="read-only"):
        asyncio.run(api.query("reader-sample", "us-central1", sql, []))


def test_denied_query_or_redirect_never_changes_service(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLOUD_QUOTA_PROJECT", raising=False)
    async def run():
        history = []
        def redirect(request):
            history.append(str(request.url))
            return httpx.Response(307, headers={"Location": "https://other.example/redirect"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(redirect), follow_redirects=True) as http:
            with pytest.raises(GoogleAPIError) as failure:
                await GoogleAPIClient(http, cli=AsyncMock(return_value="token")).get(URL)
            assert history == [URL] and failure.value.status == 307
    asyncio.run(run())
