"""Keep Google REST and managed MCP reads scoped even when domains share a source ID."""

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


class RestTransport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        data = next(self.responses)
        class Response:
            status_code = data if isinstance(data, int) else 200

            def json(self):
                return data

        return Response()

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)


@pytest.mark.parametrize("encoding", ["rest", "managed-text", "managed-structured"])
def test_domain_scoped_google_entry_lookup(tmp_path, monkeypatch, encoding):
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
    if encoding == "managed-text":
        result = {"content": [{"type": "text", "text": json.dumps(payload)}]}
    remote = RestTransport(payload["entry"]) if encoding == "rest" else Transport(Reply(result))
    monkeypatch.setattr(google, "google_session", lambda project: nullcontext(remote))
    options = {} if encoding == "rest" else {"transport": "managed_mcp"}
    response = store.execute("google_mcp_entry", {"domain_id": "soporte", "source_id": "gcp-clientes", **options})
    assert response["domain"]["id"] == "soporte"
    assert response["entry"] == {
        "name": ENTRY + "soporte",
        "entryType": "table",
        "displayName": "Clientes de Soporte",
    }
    (request,) = remote.calls
    if encoding == "rest":
        assert response["transport"] == "rest" and response["origin"] == "google_catalog_rest"
        assert request[:2] == ("GET", upstream.API_ROOT + ENTRY + "soporte")
        assert request[2]["params"]["view"] == "BASIC" and not request[2]["allow_redirects"]
        assert "entrySource(displayName,description,system)" in request[2]["params"]["fields"]
        assert response["endpoint"] == upstream.API_ROOT.rstrip("/")
    else:
        assert response["transport"] == "managed_mcp" and response["origin"] == "google_managed_mcp"
        assert request["headers"]["Mcp-Name"] == "lookup_entry"
        assert request["json"]["params"]["arguments"] == {
            "view": "BASIC", "entry": ENTRY + "soporte", "location": "eu", "projectId": "example-project"}
        assert response["endpoint"] == upstream.ENDPOINT
    assert "hidden" not in json.dumps(response)
    handoff = store.prepare_catalog_skill("soporte", "remote-mcp", ["gcp-clientes"])["handoff"]
    assert handoff["source_reads"] == [{"tool": "google_mcp_entry", "arguments": {
        "domain_id": "soporte", "source_id": "gcp-clientes", "transport": "rest"}}]
    assert handoff["references"] == [ENTRY + "soporte"]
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
            upstream.lookup_member(BINDING + "ventas", ENTRY + "seleccionado", "managed_mcp")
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
    status = DomainStore(tmp_path / "domains.sqlite3").google_mcp_status("managed_mcp")
    assert status["reachable"] and status["auth_mode"] == "gcloud"
    assert status["tools"] == ["lookup_entry"] and status["project"] == "profile-project"
    assert not (tmp_path / "catalog.sqlite3").exists()
    assert remote.calls[-1]["json"]["params"]["cursor"] == "page2"
    Workflow(tmp_path).configure(project="saved-project", location="eu")
    monkeypatch.setattr(google, "gcloud_project", lambda: pytest.fail("saved project must take precedence"))
    monkeypatch.setattr(upstream.requests, "Session", lambda: nullcontext(Transport(Reply(status=503))))
    status = upstream.status(tmp_path, "managed_mcp")
    assert (status["project"], status["location"], status["reachable"]) == ("saved-project", "eu", False)
    assert "503" in status["message"]
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "new-project")
    monkeypatch.setenv("KC_GOOGLE_LOCATION", "us")
    status = upstream.status(tmp_path, "managed_mcp")
    assert (status["project"], status["location"]) == ("new-project", "us")


def test_rest_verifies_context_before_cross_project_get_and_never_retries_with_managed_mcp(monkeypatch):
    member = ENTRY + "verified"
    search = {"results": [{"dataplexEntry": {"name": member}}]}
    remote = RestTransport(search, {"name": ENTRY + "foreign"}, search, 403, {"results": []})
    monkeypatch.setattr(google, "google_session", lambda project: nullcontext(remote))
    for error in ("different entry", "403", "does not include"):
        with pytest.raises((CatalogError, ValueError), match=error):
            upstream.lookup_member(BINDING + "ventas", member)
    assert [method for method, _, _ in remote.calls] == ["POST", "GET", "POST", "GET", "POST"]
    for method, url, kwargs in remote.calls:
        assert url.startswith(upstream.API_ROOT) and not kwargs["allow_redirects"]
        if method == "POST":
            assert url.endswith("projects/example-project/locations/global:searchEntries")
            assert kwargs["params"]["contexts"] == BINDING + "ventas"
        else:
            assert url == upstream.API_ROOT + member


def test_public_rest_status_discovers_get_entry_without_using_credentials_or_mcp(tmp_path, monkeypatch):
    description = "dataplex.projects.locations.entryGroups.entries.get"
    path = "resources/projects/resources/locations/resources/entryGroups/resources/entries/methods/get/id"
    for key in reversed(path.split("/")):
        description = {key: description}
    remote = RestTransport(description, 503)
    monkeypatch.setattr(upstream.requests, "Session", lambda: nullcontext(remote))
    monkeypatch.setattr(google, "google_auth_mode", lambda: "gcloud")
    monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "example-project")
    store = DomainStore(tmp_path / "domains.sqlite3")
    status = store.execute("google_mcp_status", {})
    assert status["reachable"] and status["tools"] == ["entries.get"] and status["transport"] == "rest"
    (method, url, args), = remote.calls
    assert (method, url) == ("GET", upstream.DISCOVERY) and not args["allow_redirects"]
    assert args["params"] == {"version": "v1"}
    assert not store.google_mcp_status()["reachable"]
    with pytest.raises(ValueError, match="rest or managed_mcp"):
        store.google_mcp_status("other")
    assert len(remote.calls) == 2
