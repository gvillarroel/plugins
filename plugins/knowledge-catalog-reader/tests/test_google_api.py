import asyncio
from email.utils import formatdate
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import google_api
from google_api import GoogleAPIClient, GoogleAPIError


URL = "https://dataplex.googleapis.com/v1/projects/reader-sample/locations/us-central1/entryGroups"


@pytest.mark.parametrize("unexpected_cache", [False, True])
def test_a_revoked_column_grant_never_returns_an_earlier_result(unexpected_cache):
    def query(request):
        body = json.loads(request.content)
        if body.get("useQueryCache") is False and not unexpected_cache:
            return httpx.Response(403, json={"error":{"errors":[{"reason":"accessDenied"}],
                "message":"The caller lacks permission to read the requested column."}})
        return httpx.Response(200, json={"jobComplete":True, "cacheHit":True,
            "schema":{"fields":[{"name":"document","type":"STRING"}]}, "rows":[{"f":[{"v":"previous result"}]}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(query)) as http:
            with pytest.raises(GoogleAPIError) as err:
                await GoogleAPIClient(http, cli=AsyncMock(return_value="current")).query(
                    "reader-sample","us-east1","SELECT document FROM `reader-sample.test.documents`",[])
        assert (err.value.status,err.value.reason)==((None,"UNEXPECTED_CACHED_RESULT") if unexpected_cache else (403,"accessDenied"))
        assert "previous result" not in str(err.value)
    asyncio.run(run())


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
                assert body["useQueryCache"] is False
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


def test_retry_after_and_one_credential_refresh_have_independent_budgets():
    async def run():
        cli = AsyncMock(side_effect=["old", "fresh"])
        sleep, sent = AsyncMock(), []
        def handle(request):
            sent.append(request.headers["Authorization"])
            replies = [httpx.Response(503, headers={"Retry-After": "2"}), httpx.Response(401),
                       httpx.Response(429, headers={"Retry-After": "1"}), httpx.Response(200, json={"done": True})]
            return replies[len(sent) - 1]
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            assert await GoogleAPIClient(http, cli=cli, sleep=sleep).get(URL) == {"done": True}
        assert sent == ["Bearer old", "Bearer old", "Bearer fresh", "Bearer fresh"]
        assert [call.args for call in sleep.await_args_list] == [(2,), (1,)] and cli.await_count == 2
    asyncio.run(run())


def test_lost_query_reply_resubmits_the_exact_body_and_request_id(monkeypatch):
    monkeypatch.delenv("KC_READER_QUERY_PROJECT", raising=False)
    async def run():
        bodies, sleep = [], AsyncMock()
        def handle(request):
            bodies.append(request.content)
            if len(bodies) == 1:
                raise httpx.ReadTimeout("Response was interrupted", request=request)
            return httpx.Response(200, json={"jobComplete": True,
                "jobReference": {"projectId": "reader-sample", "jobId": "job_1"}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=AsyncMock(return_value="token"), sleep=sleep)
            assert await api.query("reader-sample", "US", "SELECT @n", []) == []
        assert len(bodies) == 2 and bodies[0] == bodies[1] and len(json.loads(bodies[0])["requestId"]) == 36
        assert sleep.await_count == 1
    asyncio.run(run())


@pytest.mark.parametrize(("status", "delay", "attempts", "extra"), [
    (503, "0", 3, "exhausted"), (429, "300", 1, "Retry-After"), (403, "1", 1, None), (400, None, 1, None),
])
def test_final_google_diagnostic_survives_retry_or_iam_failure(status, delay, attempts, extra):
    async def run():
        count, sleep = 0, AsyncMock()
        def handle(request):
            nonlocal count
            count += 1
            return httpx.Response(status, headers={"Retry-After": delay} if delay else {},
                json={"error":{"details":[{"reason":"GOOGLE_DETAIL"}], "message":"The upstream reason."}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            with pytest.raises(GoogleAPIError) as failure:
                await GoogleAPIClient(http, cli=AsyncMock(return_value="token"), sleep=sleep).get(URL)
        assert (failure.value.status, failure.value.reason) == (status, "GOOGLE_DETAIL")
        assert "The upstream reason." in str(failure.value)
        if extra:
            assert extra in str(failure.value)
        assert count == attempts and sleep.await_count == attempts - 1
    asyncio.run(run())


def test_http_date_retry_after_is_relative_to_current_time(monkeypatch):
    now = 1800000000
    monkeypatch.setattr(google_api.time, "time", lambda: now)
    assert google_api._retry_delay(formatdate(now + 4, usegmt=True), 0) == 4
    assert google_api._retry_delay(formatdate(now - 4, usegmt=True), 0) == 0
    assert 0.5 <= google_api._retry_delay("unavailable", 0) <= 0.75


def test_repeated_service_timeouts_have_a_diagnostic_and_a_finite_budget():
    async def run():
        handle = AsyncMock(side_effect=httpx.ReadTimeout("fixture timeout"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=AsyncMock(return_value="token"), sleep=AsyncMock())
            with pytest.raises(GoogleAPIError, match="exhausted") as failure:
                await api.get(URL)
            assert failure.value.reason == "REQUEST_TIMEOUT"
            assert handle.await_count == 3 and api.sleep.await_count == 2
    asyncio.run(run())


@pytest.mark.parametrize("tokens, attempts", [(["same", "same"], 1), (["first", "second"], 2)])
def test_denied_credentials_are_refreshed_only_once(tokens, attempts):
    async def run():
        seen = []
        def handle(request):
            seen.append(request.headers["Authorization"])
            return httpx.Response(401, json={"error":{"status":"UNAUTHENTICATED"}})
        cli, sleep = AsyncMock(side_effect=tokens), AsyncMock()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            with pytest.raises(GoogleAPIError, match="UNAUTHENTICATED"):
                await GoogleAPIClient(http, cli=cli, sleep=sleep).get(URL)
        assert len(seen) == attempts and len(set(seen)) == attempts and cli.await_count == 2
        sleep.assert_not_awaited()
    asyncio.run(run())


def test_concurrent_denials_share_the_refresh_even_when_gcloud_reissues_the_denied_token():
    async def run():
        cli = AsyncMock(side_effect=["same", "same"])
        ready, count = asyncio.Event(), 0
        async def handle(request):
            nonlocal count
            count += 1
            if count == 4:
                ready.set()
            await ready.wait()
            return httpx.Response(401)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=cli)
            errors = await asyncio.gather(*(api.get(URL) for _ in range(4)), return_exceptions=True)
        assert all(isinstance(error, GoogleAPIError) and error.status == 401 for error in errors)
        assert count == 4 and cli.await_count == 2
    asyncio.run(run())


def test_unpinned_post_is_submitted_only_once():
    async def run():
        handle = AsyncMock(return_value=httpx.Response(503))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=AsyncMock(return_value="token"), sleep=AsyncMock())
            with pytest.raises(GoogleAPIError) as failure:
                await api.post("https://bigquery.googleapis.com/bigquery/v2/projects/reader-sample/queries",
                               json={"query":"SELECT 1","useLegacySql":False})
        assert failure.value.status == 503 and handle.await_count == 1
        api.sleep.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize("page, change", [
    ("first", {"projectId":"another-project"}), ("first", {"location":"EU"}),
    ("poll", {"jobId":"another-job"}), ("poll", {"location":"EU"}),
])
def test_supplied_job_identity_is_checked_before_returning_rows(monkeypatch, page, change):
    monkeypatch.delenv("KC_READER_QUERY_PROJECT", raising=False)
    job = {"projectId":"reader-sample", "location":"us-central1", "jobId":"work"}
    def handle(request):
        if page == "poll" and request.method == "POST":
            return httpx.Response(200, json={"jobReference":job, "jobComplete":False})
        return httpx.Response(200, json={"jobComplete":True,"jobReference":{**job, **change}})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            with pytest.raises(ValueError, match="job, project or region"):
                await GoogleAPIClient(http, cli=AsyncMock(return_value="token")).query(
                    "reader-sample", "us-central1", "SELECT 1", [])
    asyncio.run(run())


@pytest.mark.parametrize("caller_cancels", [False, True])
def test_query_budget_expiry_identifies_the_job_and_keeps_cancellation_separate(monkeypatch, caller_cancels):
    monkeypatch.delenv("KC_READER_QUERY_PROJECT", raising=False)
    async def run():
        deadline = asyncio.timeout(None)
        monkeypatch.setattr(google_api.asyncio, "timeout", lambda seconds: deadline)
        job = {"projectId": "reader-sample", "jobId": "running-job", "location": "us-central1"}
        async def handle(request):
            if request.method == "POST":
                return httpx.Response(200, json={"jobReference": job, "jobComplete": False})
            if caller_cancels:
                raise asyncio.CancelledError()
            deadline.reschedule(asyncio.get_running_loop().time())
            await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            with pytest.raises(asyncio.CancelledError if caller_cancels else GoogleAPIError) as failure:
                await GoogleAPIClient(http, cli=AsyncMock(return_value="token")).query(
                    "reader-sample", "us-central1", "SELECT 1", [])
        if not caller_cancels:
            assert failure.value.reason == "QUERY_TIMEOUT"
            assert "reader-sample/us-central1" in str(failure.value) and "running-job" in str(failure.value)
    asyncio.run(run())
