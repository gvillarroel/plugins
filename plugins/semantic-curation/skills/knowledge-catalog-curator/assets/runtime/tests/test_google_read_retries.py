"""Exercise the production Google session with only its authenticated HTTP hop replaced."""

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest
import requests
from google.auth.credentials import AnonymousCredentials
from google.auth.transport.requests import AuthorizedSession

from knowledge_catalog import google_identity as identity
from knowledge_catalog.domain_google_import import GoogleHttpError, google_request
from knowledge_catalog.gcp import CatalogClient

URL = "https://dataplex.googleapis.com/v1/projects/one-project/locations/us-central1/entryGroups/test"
PATH = URL.split("/v1/")[1]


def replay(monkeypatch, outcomes):
    calls, sleeps = [], []
    def hop(self, method, url, **options):
        calls.append((method, url, options.copy()))
        code, headers = outcomes[len(calls) - 1]
        response = requests.Response()
        response.status_code = code
        response.headers.update(headers)
        response._content = b'{"uid":"same-uid"}'
        response._content_consumed = True
        return response
    monkeypatch.setattr(AuthorizedSession, "request", hop)
    monkeypatch.setattr(identity.time, "sleep", sleeps.append)
    monkeypatch.setattr(identity.random, "random", lambda: 0.25)
    return identity._CatalogSession(AnonymousCredentials()), calls, sleeps


def test_snapshot_read_retries_same_get_with_server_delay(monkeypatch):
    session, calls, sleeps = replay(monkeypatch, [(429, {"Retry-After": "4"}), (503, {}), (200, {})])
    assert google_request(session, {"method": "GET", "url": URL}) == {"uid": "same-uid"}
    assert [(method, url) for method, url, _ in calls] == [("GET", URL)] * 3
    assert sleeps == [4, 2.25]
    assert all(options["allow_redirects"] is False and 0 < options["timeout"] <= 30 for _, _, options in calls)


def test_catalog_read_honors_http_date_without_disclosing_content(monkeypatch):
    class FixedDate(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 30, 6, tzinfo=tz)
    monkeypatch.setattr(identity, "datetime", FixedDate)
    date = format_datetime(FixedDate.now(UTC) + timedelta(seconds=8), usegmt=True)
    session, calls, sleeps = replay(monkeypatch, [(503, {"Retry-After": date}), (200, {})])
    assert CatalogClient("one-project", "us-central1", session=session)._request("GET", PATH)["uid"] == "same-uid"
    assert len(calls) == 2 and sleeps == [8]


def test_shorter_caller_deadline_preserved(monkeypatch):
    session, calls, sleeps = replay(monkeypatch, [(429, {})])
    assert session.request("GET", URL, timeout=0.5).status_code == 429
    assert len(calls) == 1 and sleeps == []


@pytest.mark.parametrize(("method", "code", "headers"), [
    ("POST", 429, {}), ("PATCH", 503, {}), ("DELETE", 500, {}), ("GET", 403, {}),
    ("GET", 404, {}), ("GET", 501, {}), ("GET", 429, {"Retry-After": "120"}),
])
def test_never_repeats_mutation_or_retries_before_budget_allows(monkeypatch, method, code, headers):
    session, calls, sleeps = replay(monkeypatch, [(code, headers)])
    with pytest.raises(GoogleHttpError) as error:
        google_request(session, {"method": method, "url": URL})
    assert error.value.status == code and len(calls) == 1 and sleeps == []


@pytest.mark.parametrize("code", [408, 429, 500, 502, 503, 504])
def test_transient_read_exhaustion_preserves_status_and_attempt_limit(monkeypatch, code):
    session, calls, sleeps = replay(monkeypatch, [(code, {"Retry-After": "invalid"})] * 3)
    with pytest.raises(GoogleHttpError) as error:
        google_request(session, {"method": "GET", "url": URL})
    assert error.value.status == code and len(calls) == 3 and sleeps == [1.25, 2.25]
