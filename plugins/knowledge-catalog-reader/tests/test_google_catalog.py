import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch

from mcp.shared.memory import create_connected_server_and_client_session
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import google_catalog
from google_catalog import GoogleCatalog
from assets import catalog_assets
import main
from reader import NATIVE_URI, SCOPED_URI, consumption, find_domains
import upstream


SOUTH = {"project": "delta-project", "project_number": "1000001", "location": "us-south1", "id": "research",
         "title": "Research", "revision": 4}
EAST = {**SOUTH, "location": "us-east1"}
OTHER = {**SOUTH, "project": "other-project", "project_number": "1000002"}
HOME = SCOPED_URI.format(**SOUTH, domain_id=SOUTH["id"])
NATIVE_HOME = NATIVE_URI.format(**SOUTH, domain_id=SOUTH["id"])
NATIVE = {**SOUTH, "revision": None, "state": "native_domain", "editorial_status": "unpublished",
          "binding": "projects/delta-project/locations/us-south1/dataDomains/research",
          "uid": "native-owner", "bindings": [{"resource": "//bigquery.googleapis.com/projects/other-project/datasets/fieldwork"}],
          "bindings_complete": True}


@pytest.fixture
def catalog(monkeypatch):
    async def discover(api, *, project, location, native_id=None):
        def visible(d):
            return (project in (None, d["project"], d["project_number"]) and location in (None, d["location"]))
        return {"snapshots": [s for s in (OTHER, EAST, SOUTH, {**SOUTH, "revision": 2}) if visible(s)],
                "native_domains": [d for d in (NATIVE,) if visible(d)],
                "complete": True, "diagnostics": [], "native_coverage": []}
    monkeypatch.setattr(google_catalog, "discover", discover)
    return GoogleCatalog(object())


def test_repeated_short_id_yields_four_stable_references_and_native_bindings(catalog):
    async def run():
        result = await consumption(catalog, "@research")
        assert result["state"] == "ambiguous" and result["total"] == 4
        assert len({d["reference"] for d in result["choices"]}) == 4
        result = await consumption(catalog, NATIVE_HOME)
        assert result["state"] == "native_domain" and result["editorial_status"] == "unpublished"
        assert result["bindings"] == NATIVE["bindings"] and result["domain"]["reference"] == NATIVE_HOME
        by_location = await find_domains(catalog, project=SOUTH["project_number"], location="us-east1")
        assert by_location["total"] == 1 and by_location["domains"][0]["location"] == "us-east1"
        with pytest.raises(ValueError, match="conflicts"):
            await consumption(catalog, HOME, project=OTHER["project"])
    asyncio.run(run())


def test_pinned_routing_remains_in_original_project_and_location(catalog, monkeypatch):
    monkeypatch.setenv("KC_READER_QUERY_PROJECT", "authorized-job-project")
    async def run():
        def result(api, snapshot, **opts):
            assert (snapshot["project"], snapshot["location"], snapshot["revision"]) == ("delta-project", "us-south1", 2)
            assert opts == {"status": "approved", "kind": "all", "offset": 0, "limit": 25, "include_values": True}
            return {"domain_id": "research", "revision": 2, "project": SOUTH["project"], "location": SOUTH["location"],
                    "origin": "verified_bigquery_table", "scope_mode": "entry_group",
                    "entry_group": "projects/delta-project/locations/us-south1/entryGroups/research",
                    "entry_group_uid": "group", "dataset": "//bigquery.googleapis.com/projects/delta-project/datasets/kc_research_r2_123456789abc",
                    "table": "editorial_content_v1", "rows": [], "total": 0, "limit": 25, "offset": 0}
        content = AsyncMock(side_effect=result)
        monkeypatch.setattr(google_catalog, "read_content", content)
        output = await consumption(catalog, HOME, revision=2)
        assert output["revision"] == 2 and output["domain"]["revision"] == 4
        assert output["targets"]["mcp"]["server"] == "knowledge-catalog-reader"
        bq = output["targets"]["bigquery"]
        assert bq["query_endpoint"].endswith("/authorized-job-project/queries")
        assert bq["query_project"] == "authorized-job-project" and bq["table_reference"]["projectId"] == SOUTH["project"]
        assert output["domain"]["reference"] == HOME and "newer_local_revision" not in output
        with pytest.raises(ValueError, match="revision 3"):
            await consumption(catalog, HOME, revision=3)
        with pytest.raises(ValueError, match="editorial workspace"):
            await consumption(catalog, HOME, origin="workspace")
        assert content.await_count == 1
    asyncio.run(run())


def test_qualified_mcp_resources_and_native_mentions_round_trip(catalog, monkeypatch):
    @asynccontextmanager
    async def connect():
        yield catalog
    monkeypatch.setattr(main, "connect", connect)
    async def run():
        async with create_connected_server_and_client_session(main.create_server()) as client:
            mentions = await client.call_tool("mention_catalog_domains", {"query": "@research"})
            links = mentions.structuredContent["items"]
            assert len(links) == 4 and {HOME, NATIVE_HOME} <= {str(link["uri"]) for link in links}
            for link in links:
                result = await client.read_resource(link["uri"])
                assert link["uri"] in result.contents[0].text
            with pytest.raises(Exception, match="multiple"):
                await client.read_resource("kc-domain://catalog/research")
    asyncio.run(run())


def test_composer_resource_distinguishes_incomplete_google_coverage(monkeypatch):
    @asynccontextmanager
    async def connect():
        async def call(name, args):
            return {"domains": [], "complete": False, "diagnostics": [{"operation": "dataDomains.get", "status": 403}]}
        yield call
    monkeypatch.setattr(main, "connect", connect)

    async def run():
        async with create_connected_server_and_client_session(main.create_server()) as client:
            with pytest.raises(Exception, match="Some Google catalog scopes"):
                await client.read_resource("kc-domain://catalog/research")
            with pytest.raises(Exception, match="could not verify"):
                await client.read_resource(NATIVE_HOME)
    asyncio.run(run())


def test_asset_inventory_preserves_the_reference_revision_and_access_scope(catalog, monkeypatch):
    async def listed(api, snapshot, *, limit, offset):
        assert (snapshot["project"], snapshot["location"], snapshot["revision"]) == ("delta-project", "us-south1", 2)
        assert limit == 1
        return {"domain_id": "research", "project": snapshot["project"], "location": snapshot["location"],
                "revision": 2, "origin": "google_bigquery_metadata", "assets": [{"table_id": ["a", "b"][offset]}],
                "inventory_fingerprint": "ab" * 32,
                "total": 2, "limit": limit, "offset": offset, "next_offset": 1 if offset == 0 else None}

    async def run():
        tables = AsyncMock(side_effect=listed)
        monkeypatch.setattr(google_catalog, "list_assets", tables)
        assert (await catalog_assets(catalog, "@research"))["state"] == "ambiguous"
        assert (await catalog_assets(catalog, NATIVE_HOME))["state"] == "native_domain"
        with pytest.raises(ValueError, match="no published snapshot"):
            await catalog_assets(catalog, HOME, revision=3)
        tables.assert_not_awaited()
        first = await catalog_assets(catalog, HOME, revision=2, limit=1)
        assert first["state"] == "catalog_assets" and first["domain"]["reference"] == HOME
        assert first["next_page"]["arguments"] == dict(reference=HOME, project="delta-project", revision=2, limit=1,
                                                      offset=1, expected_inventory="ab" * 32)
        second = await catalog_assets(catalog, **first["next_page"]["arguments"])
        assert second["assets"][0]["table_id"] == "b" and second["next_page"] is None
        local = AsyncMock(return_value={"domains": [SOUTH]})
        assert (await catalog_assets(local, "@research"))["state"] == "google_connection_required"
        assert local.await_count == 1
    asyncio.run(run())


def test_gcloud_never_starts_a_curator_and_auto_respects_explicit_configuration(monkeypatch):
    monkeypatch.setenv("KC_READER_MCP_URL", "https://upstream.invalid/mcp")
    monkeypatch.setenv("KC_READER_BACKEND", "gcloud")
    async def run():
        with patch.object(upstream, "local_parameters", side_effect=AssertionError), patch.object(upstream, "hosted_settings", side_effect=AssertionError):
            async with upstream.connect() as call:
                assert isinstance(call, GoogleCatalog)
        monkeypatch.setenv("KC_READER_BACKEND", "auto")
        monkeypatch.delenv("KC_READER_MCP_URL")
        monkeypatch.delenv("KC_READER_PLUGIN_ROOT", raising=False)
        with patch.object(upstream, "local_parameters", side_effect=upstream.LocalCatalogMissing):
            async with upstream.connect() as call:
                assert isinstance(call, GoogleCatalog)
        monkeypatch.setenv("KC_READER_PLUGIN_ROOT", "/operator-chosen-plugin")
        with patch.object(upstream, "local_parameters", side_effect=upstream.LocalCatalogMissing("Missing explicit installation")):
            with pytest.raises(upstream.LocalCatalogMissing, match="explicit"):
                async with upstream.connect():
                    pass
    asyncio.run(run())


@pytest.mark.parametrize(("mode", "checkbox", "operator", "direct"), [
    (None, "true", "catalog", True),
    (None, "false", "catalog", False),
    (None, "false", "gcloud", True),
    ("gcloud", "false", "catalog", True),
    ("catalog", "true", "gcloud", False),
    ("auto", "true", "gcloud", False),
])
def test_desktop_backend_only_overrides_operator_when_checked(monkeypatch, mode, checkbox, operator, direct):
    monkeypatch.setenv("KC_READER_BACKEND", operator)
    monkeypatch.setenv("KC_READER_DESKTOP_GCLOUD", checkbox)
    monkeypatch.setenv("KC_READER_PLUGIN_ROOT", "/explicit-curator")
    monkeypatch.delenv("KC_READER_MCP_URL", raising=False)
    monkeypatch.delenv("KC_READER_MCP_TOKEN", raising=False)
    with patch.object(upstream, "local_parameters", side_effect=upstream.LocalCatalogMissing("test curator")) as local:
        async def run():
            if direct:
                async with upstream.connect(mode=mode) as connected:
                    assert isinstance(connected, GoogleCatalog)
                local.assert_not_called()
            else:
                with pytest.raises(upstream.LocalCatalogMissing, match="test curator"):
                    async with upstream.connect(mode=mode):
                        pytest.fail("The explicitly selected curator was missing")
                local.assert_called_once()
        asyncio.run(run())
