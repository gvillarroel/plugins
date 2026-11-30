"""Pin domain ownership, pagination and read-only upstream contracts without credentials."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from knowledge_catalog import domain_provider as dp
from knowledge_catalog import google_identity as identity
from knowledge_catalog.gcp import API_ROOT, CatalogError

PARENT = "projects/mixed-catalog/locations/us-central1"
SALES = PARENT + "/dataDomains/sales"
RISK = PARENT + "/dataDomains/risk"
ENTRY = "projects/data-sources/locations/eu/entryGroups/@bigquery/entries/orders"
ANOTHER = ENTRY.replace("orders", "customers")
SEARCH = "projects/mixed-catalog/locations/global:searchEntries"


class Queue:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url.removeprefix(API_ROOT), kwargs))
        data = self.responses.pop(0)

        class Response:
            status_code = data if isinstance(data, int) else 200

            def json(self):
                return data

        return Response()


def hit(name=ENTRY, title="Pedidos"):
    return {"dataplexEntry": {"name": name, "entrySource": {"displayName": title, "system": "BIGQUERY"}}}


def test_native_scope_on_every_page_including_cross_project_members():
    first = {"results": [hit()], "nextPageToken": "next"}
    second = {"results": [hit(), hit(ANOTHER)]}
    session = Queue(first, second)
    rows = dp.discover(SALES, "orders OR type=view", session=session)
    assert [row["reference"] for row in rows] == [ENTRY, ANOTHER]
    assert rows[0]["title"] == rows[1]["title"] and rows[0]["id"] != rows[1]["id"]
    for method, path, args in session.calls:
        assert method == "POST" and path == SEARCH and "json" not in args
        assert args["params"]["contexts"] == SALES and args["params"]["query"] == "orders OR type=view"
    assert [args["params"]["pageToken"] for _, _, args in session.calls] == ["", "next"]
    other = dp.discover(RISK, session=Queue({"results": [hit()]}))
    assert other[0]["id"] != rows[0]["id"]


@pytest.mark.parametrize(
    "bad_page",
    [
        {"nextPageToken": "next"},
        {"nextPageToken": None},
        {"unreachable": ["us"]},
        {"results": {}},
        {"results": [{}]},
        {"results": [hit("entry without full name")]},
        {"results": [hit(title="renamed")]},
        403,
        503,
    ],
)
def test_incomplete_discovery_returns_no_partial_snapshot_or_global_fallback(bad_page):
    session = Queue({"results": [hit()], "nextPageToken": "next"}, bad_page)
    with pytest.raises(CatalogError):
        dp.discover(SALES, session=session)
    assert len(session.calls) == 2
    assert all(args["params"]["contexts"] == SALES for _, _, args in session.calls)


@pytest.mark.parametrize("bad", ["sales", SALES + "/x", SALES + "?", SALES + "/../risk", SALES.upper(), None])
def test_binding_validation_precedes_network(bad):
    session = Queue()
    with pytest.raises(ValueError):
        dp.discover(bad, session=session)
    assert session.calls == []


def test_directory_pages_are_domain_headers_and_never_fetch_assets():
    session = Queue(
        {"dataDomains": [{"name": SALES, "displayName": "Home"}], "nextPageToken": "next"},
        {"dataDomains": [{"name": RISK, "displayName": "Home", "parentDataDomain": SALES}]},
    )
    domains = dp.list_google_domains("mixed-catalog", "us-central1", session=session)
    assert [row["binding"] for row in domains] == [SALES, RISK]
    assert domains[0]["title"] == domains[1]["title"] and domains[1]["parent"] == SALES
    assert all(method == "GET" and path == PARENT + "/dataDomains" for method, path, _ in session.calls)
    with pytest.raises(CatalogError):
        dp.list_google_domains(
            "mixed-catalog",
            "us-central1",
            session=Queue({"dataDomains": [{"name": SALES.replace("mixed-catalog", "elsewhere")}]}),
        )


def test_domain_header_requires_exact_identity_and_hides_other_fields():
    with pytest.raises(CatalogError):
        dp.domain_context(SALES, session=Queue({"name": RISK}))
    row = dp.domain_context(SALES, session=Queue({"name": SALES, "uid": "abc", "contacts": {"unused": 1}}))
    assert row["binding"] == SALES and row["uid"] == "abc" and "contacts" not in row


def test_lookup_revalidates_live_membership_and_excludes_unrelated_context():
    result = {
        "resources": [
            {
                "catalogEntry": ENTRY,
                "description": "Selected",
                "schema": {"fields": [{"name": "id", "type": "STRING", "relatedResource": "foreign"}]},
                "relatedResources": [{"catalogEntry": ANOTHER, "description": "foreign"}],
            },
            {"catalogEntry": ANOTHER, "description": "foreign"},
        ]
    }
    session = Queue({"results": [hit()]}, {"context": json.dumps(result)})
    reply = dp.asset_context(SALES, ENTRY, session=session)
    assert reply["context"] == {"description": "Selected", "schema": [{"name": "id", "type": "STRING"}]}
    assert "foreign" not in json.dumps(reply)
    method, path, args = session.calls[1]
    assert path == "projects/mixed-catalog/locations/eu:lookupContext" and method == "POST"
    assert args["json"]["resources"] == [ENTRY]
    gone = Queue({"results": [hit(ANOTHER)]})
    with pytest.raises(ValueError):
        dp.asset_context(SALES, ENTRY, session=gone)
    assert len(gone.calls) == 1


@pytest.mark.parametrize(
    "result",
    [
        "bad json",
        {},
        json.dumps({"catalogEntry": ANOTHER}),
        json.dumps({"relatedResources": [{"catalogEntry": ENTRY}]}),
    ],
)
def test_unattributed_context_never_reaches_the_caller(result):
    with pytest.raises(CatalogError):
        dp.asset_context(SALES, ENTRY, session=Queue({"results": [hit()]}, {"context": result}))


def test_handoffs_bind_verified_assets_and_do_not_start_jobs():
    capabilities = dp.capabilities()
    assert len({c["id"] for c in capabilities}) == len(capabilities)
    assert all(
        c["url"].startswith("https://") and c["can_prepare"] == (c["mode"] == "handoff") for c in capabilities
    )
    toolset = {name for c in capabilities for name in c["tools"]}
    assert next(c for c in capabilities if c["id"] == "google-mcp-entry")["tools"] == ["entries.get"]
    reads = {c["id"]: c.get("read_api") for c in capabilities}
    assert reads["remote-mcp"]["methods"] == reads["discover-assets"]["methods"]
    assert reads["data-products-mcp"]["methods"] == reads["data-products"]["methods"]
    assert reads["lineage-mcp"]["service"] == "datalineage.googleapis.com"
    assert {
        "lookup_entry",
        "generate_data_insights",
        "search_dq_scans",
        "get_run_status",
        "check_data_quality",
        "update_data_product_aspects",
        "kcmd push --dry-run",
    } <= toolset
    for capability in capabilities:
        if capability["can_prepare"]:
            session = Queue({"results": [hit()]})
            result = dp.skill_handoff(SALES, capability["id"], references=[ENTRY], session=session)
            assert result["references"] == [ENTRY] and result["status"] == "prepared"
            assert result["binding"] == SALES and SALES in result["instructions"]
            assert result.get("read_api") == capability.get("read_api")
            if capability["id"] in {"lineage", "lineage-mcp"}:
                assert result["lineage_read_tool"] == "read_google_lineage"
                assert result["lineage_read_tool"] in result["instructions"]
            if capability["id"] in {"structured-scans", "unstructured-profile", "knowledge-catalog-discovery", "knowledge-catalog-enrich"}:
                assert result["scan_read_tool"] == "read_google_data_scans"
                assert "projects.locations.dataScans.get" in result["read_api"]["methods"]
            assert len(session.calls) == 1 and session.calls[0][1] == SEARCH
    with pytest.raises(ValueError):
        dp.skill_handoff(SALES, "curate-context", references=[ANOTHER], session=Queue({"results": [hit()]}))
    with pytest.raises(ValueError):
        dp.skill_handoff(SALES, "domain-discovery")


@pytest.mark.parametrize(
    ("platform", "installed"),
    [("darwin", "/opt/homebrew/bin/gcloud"), ("darwin", "/usr/local/bin/gcloud"),
     ("linux", "/snap/bin/gcloud"), ("linux", "/usr/lib/google-cloud-sdk/bin/gcloud")],
)
def test_desktop_google_cli_outside_shell_path(monkeypatch, tmp_path, platform, installed):
    monkeypatch.delenv("KC_GCLOUD_PATH", raising=False)
    monkeypatch.setattr(identity, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    home_cli = str(tmp_path / "google-cloud-sdk" / "bin" / "gcloud")
    executables = {installed: installed}
    monkeypatch.setattr(identity.shutil, "which", lambda command: executables.get(command))
    assert identity._gcloud_path() == installed
    executables[home_cli] = home_cli
    assert identity._gcloud_path() == home_cli
    executables["gcloud"] = "/path/gcloud"
    assert identity._gcloud_path() == "/path/gcloud"
    override = str(tmp_path / "operator-gcloud")
    monkeypatch.setenv("KC_GCLOUD_PATH", override)
    with pytest.raises(CatalogError, match="KC_GCLOUD_PATH"):
        identity._gcloud_path()
    executables[override] = override
    assert identity._gcloud_path() == override


def test_gcloud_session_reuses_credential_per_page_and_refreshes_after_401(monkeypatch):
    monkeypatch.setenv("KC_GOOGLE_AUTH", "gcloud")
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "quota-project")
    monkeypatch.setattr(identity, "_gcloud_path", lambda: "/sdk/gcloud")
    runner = Mock(
        side_effect=[subprocess.CompletedProcess([], 0, stdout=token) for token in ("test-first", "test-new")]
    )
    monkeypatch.setattr(identity.subprocess, "run", runner)
    headers = []
    responses = iter([(401, {}), (200, {"nextPageToken": "next"}), (200, {"dataDomains": [{"name": SALES}]})])

    def http(self, method, url, **kwargs):
        assert method == "GET" and url == API_ROOT + PARENT + "/dataDomains"
        assert kwargs["allow_redirects"] is False
        headers.append(kwargs["headers"])
        response = requests.Response()
        response.status_code, data = next(responses)
        response._content = json.dumps(data).encode()
        return response

    monkeypatch.setattr(requests.Session, "request", http)
    assert dp.list_google_domains("mixed-catalog", "us-central1")[0]["binding"] == SALES
    assert [h["authorization"] for h in headers] == [
        "Bearer test-first",
        "Bearer test-new",
        "Bearer test-new",
    ]
    assert all(h["x-goog-user-project"] == "quota-project" for h in headers)
    for call in runner.call_args_list:
        assert call.args[0] == ["/sdk/gcloud", "auth", "print-access-token", "--quiet", "--verbosity=error"]
        assert call.kwargs["stdin"] == call.kwargs["stderr"] == subprocess.DEVNULL
        assert call.kwargs["stdout"] == subprocess.PIPE and not call.kwargs.get("shell")


def test_auth_selection_respects_explicit_credentials_and_uses_adc_without_sdk(monkeypatch):
    monkeypatch.delenv("KC_GOOGLE_AUTH", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setattr(identity, "_gcloud_path", lambda: "/sdk/gcloud")
    assert dp.google_auth_mode() == "gcloud"
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/deployment/adc")
    assert dp.google_auth_mode() == "adc"
    monkeypatch.setenv("KC_GOOGLE_AUTH", "gcloud")
    assert dp.google_auth_mode() == "gcloud"
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS")
    monkeypatch.delenv("KC_GOOGLE_AUTH")
    monkeypatch.setattr(identity, "_gcloud_path", lambda: None)
    assert dp.google_auth_mode() == "adc"
    monkeypatch.setenv("KC_GOOGLE_AUTH", "typo")
    with pytest.raises(CatalogError, match="KC_GOOGLE_AUTH"):
        dp.google_auth_mode()


def test_adc_session_supports_deployment_identity_and_quota_project(monkeypatch):
    from google.auth.credentials import AnonymousCredentials

    monkeypatch.setenv("KC_GOOGLE_AUTH", "adc")
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "quota-project")
    adc = Mock(return_value=(AnonymousCredentials(), "other-project"))
    monkeypatch.setattr(identity.google.auth, "default", adc)
    with dp.google_session("mixed-catalog"):
        adc.assert_called_once_with(
            scopes=["https://www.googleapis.com/auth/cloud-platform"], quota_project_id="quota-project"
        )
    monkeypatch.setenv("GOOGLE_CLOUD_QUOTA_PROJECT", "bad\nheader")
    with pytest.raises(CatalogError, match="QUOTA_PROJECT"):
        dp.google_session("mixed-catalog")
    adc.assert_called_once()


@pytest.mark.parametrize(
    "stdout,status",
    [("fake-secret\nPRIVATE", 0), ("", 0), ("fake-secret", 1)],
)
def test_bad_gcloud_credentials_never_expose_output_or_fall_back(monkeypatch, stdout, status):
    monkeypatch.setenv("KC_GOOGLE_AUTH", "gcloud")
    monkeypatch.delenv("GOOGLE_CLOUD_QUOTA_PROJECT", raising=False)
    monkeypatch.setattr(identity, "_gcloud_path", lambda: "/sdk/gcloud")
    monkeypatch.setattr(
        identity.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], status, stdout)
    )
    adc = Mock()
    monkeypatch.setattr(identity.google.auth, "default", adc)
    with dp.google_session("mixed-catalog") as session:
        assert session.credentials.quota_project_id == "mixed-catalog"
        with pytest.raises(CatalogError, match="gcloud auth login") as error:
            session.credentials.refresh(None)
    assert "secret" not in str(error.value) and "PRIVATE" not in str(error.value)
    adc.assert_not_called()


def test_active_project_uses_current_config_and_handles_unset_value(monkeypatch):
    gcloud = Mock(side_effect=["project-foo", "(unset)"])
    monkeypatch.setattr(identity, "_gcloud", gcloud)
    assert dp.gcloud_project() == "project-foo"
    assert gcloud.call_args.args == ("config", "get", "project")
    with pytest.raises(CatalogError, match="config set project"):
        dp.gcloud_project()


def test_missing_or_unusable_sdk_gives_actionable_error(monkeypatch):
    monkeypatch.setenv("KC_GCLOUD_PATH", "gcloud.cmd")
    with pytest.raises(CatalogError, match="absolute path"):
        dp.gcloud_project()
    monkeypatch.setattr(identity, "_gcloud_path", lambda: None)
    with pytest.raises(CatalogError, match="Google Cloud CLI"):
        dp.gcloud_project()
    monkeypatch.setattr(identity, "_gcloud_path", lambda: "/sdk/gcloud")
    monkeypatch.setattr(identity.subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired([], 25)))
    with pytest.raises(CatalogError, match="timed out"):
        dp.gcloud_project()
