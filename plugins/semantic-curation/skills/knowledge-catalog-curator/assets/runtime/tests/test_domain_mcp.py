"""Keep Google MCP reads scoped even when another domain uses the same local source ID."""

import json
from contextlib import nullcontext

import pytest

from knowledge_catalog import domain_mcp as upstream
from knowledge_catalog import domain_provider as google
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow

BINDING = "projects/example-project/locations/us-central1/dataDomains/"
ENTRY = "projects/source-project/locations/eu/entryGroups/warehouse/entries/"


class Transport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def post(self, url, **kwargs):
        assert url == upstream.ENDPOINT
        assert kwargs["allow_redirects"] is False
        assert kwargs["timeout"] > 0
        assert kwargs["headers"]["MCP-Protocol-Version"] == upstream.PROTOCOL
        self.calls.append(kwargs)
        return next(self.responses)


class Reply:
    def __init__(self, result=None, status=200):
        self.status_code = status
        self.result = result

    def json(self):
        return {"jsonrpc": "2.0", "id": 1, "result": self.result}


@pytest.mark.parametrize("text_result", [True, False])
def test_domain_scoped_google_mcp_lookup(tmp_path, monkeypatch, text_result):
    store = DomainStore(tmp_path / "domains.sqlite3")
    identities = {BINDING + suffix: suffix for suffix in ("ventas", "soporte")}
    monkeypatch.setattr(google, "domain_context", lambda binding: {"uid": identities[binding]})
    eligible = {}

    def discover(binding, *, session=None):
        return eligible[binding]

    monkeypatch.setattr(google, "discover", discover)
    for domain in ("ventas", "soporte"):
        binding = BINDING + domain
        eligible[binding] = [
            {"kind": "source", "id": "gcp-clientes", "reference": ENTRY + domain, "title": "Clientes"}
        ]
        store.request_domain(domain, domain.capitalize(), binding=binding)
        store.domain_action(domain, "sync", 1)

    payload = {
        "entry": {
            "name": ENTRY + "soporte",
            "entryType": "table",
            "entrySource": {"displayName": "Clientes de Soporte", "ancestors": ["hidden"]},
            "parentEntry": "hidden",
            "aspects": {"hidden-related-entry": "hidden"},
        }
    }
    result = {"structuredContent": payload}
    if text_result:
        result = {"content": [{"type": "text", "text": json.dumps(payload)}]}
    remote = Transport(Reply(result))
    monkeypatch.setattr(google, "google_session", lambda project: nullcontext(remote))
    response = store.execute("google_mcp_entry", {"domain_id": "soporte", "source_id": "gcp-clientes"})
    assert response["domain"]["id"] == "soporte"
    assert response["entry"] == {
        "name": ENTRY + "soporte",
        "entryType": "table",
        "displayName": "Clientes de Soporte",
    }
    (request,) = remote.calls
    assert request["headers"]["Mcp-Name"] == "lookup_entry"
    assert request["json"]["params"]["arguments"] == {
        "view": "BASIC",
        "entry": ENTRY + "soporte",
        "location": "eu",
        "projectId": "example-project",
    }
    assert "hidden" not in json.dumps(response)
    eligible[BINDING + "soporte"].clear()
    with pytest.raises(ValueError, match="does not include"):
        store.google_mcp_entry("soporte", "gcp-clientes")
    identities[BINDING + "ventas"] = "recreated"
    with pytest.raises(ValueError, match="identity"):
        store.google_mcp_entry("ventas", "gcp-clientes")
    assert len(remote.calls) == 1


def test_reject_substituted_record_and_redact_error(monkeypatch):
    remote = Transport(
        Reply({"structuredContent": {"entry": {"name": ENTRY + "otro"}}}),
        Reply({"isError": True, "content": [{"type": "text", "text": "foreign-title"}]}),
        Reply(status=403),
    )
    monkeypatch.setattr(google, "google_session", lambda project: nullcontext(remote))
    monkeypatch.setattr(google, "discover", lambda *args, **kwargs: [{"reference": ENTRY + "seleccionado"}])
    for error in ("different entry", "rejected", "denied"):
        with pytest.raises(CatalogError, match=error) as caught:
            upstream.lookup_member(BINDING + "ventas", ENTRY + "seleccionado")
        assert "foreign-title" not in str(caught.value)


def test_discovery_defaults_pagination_and_separate_identity(tmp_path, monkeypatch):
    for key in (
        "GOOGLE_CLOUD_PROJECT",
        "CLOUDSDK_CORE_PROJECT",
        "CLOUDSDK_COMPUTE_REGION",
        "KC_GOOGLE_LOCATION",
    ):
        monkeypatch.delenv(key, raising=False)
    remote = Transport(
        Reply({"tools": [], "nextCursor": "page2"}), Reply({"tools": [{"name": "lookup_entry"}]})
    )
    monkeypatch.setattr(upstream.requests, "Session", lambda: nullcontext(remote))
    monkeypatch.setattr(
        google, "google_session", lambda *a: pytest.fail("public tools/list requested a token")
    )
    monkeypatch.setattr(google, "google_auth_mode", lambda: "gcloud")
    monkeypatch.setattr(google, "gcloud_project", lambda: "profile-project")
    status = DomainStore(tmp_path / "domains.sqlite3").google_mcp_status()
    assert status["reachable"] and status["auth_mode"] == "gcloud"
    assert status["tools"] == ["lookup_entry"] and status["project"] == "profile-project"
    assert not (tmp_path / "catalog.sqlite3").exists()
    assert remote.calls[-1]["json"]["params"]["cursor"] == "page2"
    Workflow(tmp_path).configure(project="saved-project", location="eu")
    monkeypatch.setattr(google, "gcloud_project", lambda: pytest.fail("saved project must take precedence"))
    monkeypatch.setattr(upstream.requests, "Session", lambda: nullcontext(Transport(Reply(status=503))))
    status = upstream.status(tmp_path)
    assert (status["project"], status["location"], status["reachable"]) == ("saved-project", "eu", False)
    assert "503" in status["message"]
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "new-project")
    monkeypatch.setenv("KC_GOOGLE_LOCATION", "us")
    status = upstream.status(tmp_path)
    assert (status["project"], status["location"]) == ("new-project", "us")
