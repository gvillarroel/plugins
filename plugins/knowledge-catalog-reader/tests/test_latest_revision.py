import asyncio
from contextlib import asynccontextmanager
import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from test_google_directory import (
    CRM, FIRST, EAST, WEST, SECOND, API, datasets_url, domains_url, error, group,
    groups_url, project,
)
from google_catalog import GoogleCatalog
from main import create_server
from reader import SCOPED_URI, consumption, find_domains


def home(project_id=FIRST, location=EAST):
    return SCOPED_URI.format(project=project_id, location=location, domain_id="topic")


def test_latest_visible_revision_is_numeric_and_scoped_across_pages_and_retries(monkeypatch):
    api = API()
    for key in ("KC_READER_PROJECTS", "KC_READER_DESKTOP_PROJECTS", "KC_READER_LOCATIONS", "KC_READER_DESKTOP_LOCATIONS"):
        monkeypatch.delenv(key, raising=False)
    for pid, number in [(FIRST, "123456789012"), (SECOND, "987654321010")]:
        api.add(f"{CRM}/{pid}", project(pid, number))
        api.add(datasets_url(pid), {})
        for region in (EAST, WEST):
            api.add(domains_url(pid, region), {})
    api.add(CRM + ":search", {"projects": [project(FIRST, "123456789012"), project(SECOND, "987654321010")]})
    for region in (EAST, "-"):
        api.add(groups_url(FIRST, region), {"entryGroups": [group(rev=9), group(rev=7)], "nextPageToken": "tail"})
        api.add(groups_url(FIRST, region), error(403), "tail")
    api.add(groups_url(SECOND, "-"), {"entryGroups": [group(SECOND, rev=42), group(SECOND, WEST, rev=58)]})
    api.add(groups_url(SECOND, EAST), {"entryGroups": [group(SECOND, rev=42)]})
    catalog = GoogleCatalog(api)

    @asynccontextmanager
    async def connect():
        yield catalog

    async def run():
        directory = await find_domains(catalog)
        headers = {d["reference"]: d for d in directory["domains"]}
        partial = headers[home()]
        assert partial["revision"] == 9 and partial["available_revisions"] == [9, 7]
        assert partial["revision_discovery"] == "partial"
        assert [(d["operation"], d["status"]) for d in partial["revision_diagnostics"]] == [("entryGroups.list", 403)]
        for key, revision in [(home(SECOND), 42), (home(SECOND, WEST), 58)]:
            assert headers[key]["available_revisions"] == [revision]
            assert headers[key]["revision_discovery"] == "complete" and "revision_diagnostics" not in headers[key]
        with pytest.raises(ValueError, match="Could not verify revision 12.*incomplete.*PERMISSION_DENIED"):
            await consumption(catalog, home(), revision=12)
        with pytest.raises(ValueError, match="no published snapshot.*revision 12"):
            await consumption(catalog, home(SECOND), revision=12)

        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            resource = await client.read_resource(home())
            assert json.loads(resource.contents[0].text)["revision_discovery"] == "partial"
            api.add(groups_url(FIRST, EAST), {"entryGroups": [group(rev=12), group(rev=10), group(rev=7)]}, "tail")
            resource = await client.read_resource(home())
            restored = json.loads(resource.contents[0].text)
            assert restored["revision"] == 12 and restored["available_revisions"] == [12, 10, 9, 7]
            assert restored["revision_discovery"] == "complete" and "revision_diagnostics" not in restored
    asyncio.run(run())


@pytest.mark.parametrize("reported_location", [WEST, WEST.upper(), f"projects/{FIRST}/locations/{WEST}"])
def test_unreachable_regions_only_limit_their_own_publication_history(monkeypatch, reported_location):
    api = API()
    for key in ("KC_READER_LOCATIONS", "KC_READER_DESKTOP_LOCATIONS"):
        monkeypatch.delenv(key, raising=False)
    api.add(f"{CRM}/{FIRST}", project())
    api.add(datasets_url(), {"unreachable": [reported_location]})
    api.add(groups_url(FIRST, "-"), {"entryGroups": [group(rev=13), group(loc=WEST, rev=8)]})
    for loc in (WEST, EAST):
        api.add(domains_url(FIRST, loc), {})
    page = asyncio.run(find_domains(GoogleCatalog(api), project=FIRST))
    assert page["complete"] is False
    assert {d["location"]: d["revision_discovery"] for d in page["domains"]} == {EAST: "complete", WEST: "partial"}
