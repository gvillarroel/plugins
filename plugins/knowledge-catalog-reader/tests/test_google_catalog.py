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
    async def discover(api, *, project, location):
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
