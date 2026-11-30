import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from test_google_content import Source, snapshot, version
import google_catalog
from google_catalog import GoogleCatalog
from main import create_server
from reader import SCOPED_URI, consumption


@pytest.mark.parametrize("formal,index,changed_field", [
    (False, True, "entry_group_uid"), (True, False, "uid"), (True, True, "assignment_uid"),
    (False, True, "snapshot"),
])
def test_page_actions_pin_the_catalog_identity_without_extra_iam(monkeypatch, formal, index, changed_field):
    original = snapshot(formal=formal, index=index)
    original["title"] = "Science"
    visible = [deepcopy(original)]

    async def discover(api, **scope):
        return {"snapshots": deepcopy(visible)}
    monkeypatch.setattr(google_catalog, "discover", discover)
    rows = [version(original, name, key="domain/" + name) for name in ["description", "purpose"]]
    for row in rows:
        row.update(category="context", is_context=True, is_definition=False)
    api = Source(original, rows)
    ref = SCOPED_URI.format(**original, domain_id=original["id"])
    catalog = GoogleCatalog(api)

    @asynccontextmanager
    async def connect():
        yield catalog

    async def run():
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            async def call(name, args):
                response = await client.call_tool(name, args)
                assert not response.isError, response.content[0].text
                return response.structuredContent

            first = await call("get_domain_consumption", {"reference": ref, "status": "pending", "limit": 1,
                                                         "connection": "google"})
            empty = await call("get_domain_consumption", {"reference": ref, "status": "approved"})
            for action in (first["next_page"], first["targets"]["mcp"], first["read_counts"], first["read_assets"],
                           first["records"][0]["read_record"]):
                assert action["arguments"]["connection"] == "google"
            assert "connection" not in empty["read_counts"]["arguments"]
            fingerprint = first["domain"]["selected_publication"]["fingerprint"]
            assert len(fingerprint) == 64 and empty["read_counts"]["arguments"]["expected_publication"] == fingerprint
            assert first["records"][0]["read_record"]["arguments"]["expected_publication"] == fingerprint
            assert first["read_assets"]["arguments"]["expected_publication"] == fingerprint
            assert first["targets"]["mcp"]["arguments"]["expected_publication"] == fingerprint
            next_page = first["next_page"]
            assert next_page["arguments"]["expected_publication"] == fingerprint
            visible.append({**snapshot(rev=15, formal=formal, index=index), "title": "New edition"})
            second = await call(next_page["tool"], next_page["arguments"])
            assert second["revision"] == 7 and second["domain"]["revision"] == 15
            assert second["domain"]["selected_publication"] == first["domain"]["selected_publication"]
            assert second["records"][0]["content_key"] == "domain/purpose"
            visible[0][changed_field] = "ab" * 12
            prior = (len(api.queries), len(api.gets))
            scope = dict(reference=ref, revision=7, expected_publication=fingerprint)
            record = dict(**scope, content_key="domain/description", origin="google", status="pending")
            for name, args in [
                (next_page["tool"], next_page["arguments"]), ("read_catalog_record", record),
                ("get_catalog_counts", scope), ("list_catalog_assets", scope),
                ("read_catalog_graph", {**record, "content_key":"topic/science/analysis"}),
                ("read_catalog_citation", {**record, "citation_index":0}),
                ("read_catalog_document", {**record, "citation_index":0}),
            ]:
                failed = await client.call_tool(name, args)
                assert failed.isError and "changed since selection" in failed.content[0].text
            assert prior == (len(api.queries), len(api.gets))
    asyncio.run(run())


def test_bad_or_workspace_fingerprint_cannot_begin_data_reads():
    calls = []
    async def workspace(name, args):
        calls.append(name)
        return {"domains": []}
    with pytest.raises(ValueError, match="complete publication fingerprint"):
        asyncio.run(consumption(workspace, "@science", expected_publication="short"))
    assert not calls
    with pytest.raises(ValueError, match="direct Google connection"):
        asyncio.run(consumption(workspace, "@science", expected_publication="ab"*32))
    assert calls == ["list_domains"]


@pytest.mark.parametrize("complete", [True, False])
def test_a_previously_selected_domain_disappearing_cannot_fall_back_to_another_home(monkeypatch, complete):
    selected = {**snapshot(), "title": "Science"}
    visible = [selected]
    sibling = {**selected, "project": "other-project", "title": "Other science"}
    async def discover(api, **scope):
        return {"snapshots": deepcopy(visible), "complete": complete, "diagnostics": []}
    monkeypatch.setattr(google_catalog, "discover", discover)
    ref = SCOPED_URI.format(**selected, domain_id=selected["id"])
    api = Source(selected, [])
    catalog = GoogleCatalog(api)
    @asynccontextmanager
    async def connect():
        yield catalog

    async def run():
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            initial = await client.call_tool("get_domain_consumption", {"reference":ref})
            scope = initial.structuredContent["read_counts"]["arguments"]
            visible[:] = [sibling]
            before = len(api.gets), len(api.queries)
            record = {**scope, "content_key":"domain/purpose", "status":"approved", "origin":"google"}
            for tool, args in [
                ("get_domain_consumption",scope), ("get_catalog_counts",scope), ("list_catalog_assets",scope),
                ("read_catalog_record",record), ("read_catalog_graph",{**record,"content_key":"topic/science/analysis"}),
                ("read_catalog_citation",{**record,"citation_index":0}), ("read_catalog_document",{**record,"citation_index":0})
            ]:
                response = await client.call_tool(tool,args)
                assert not response.isError, response.content
                result = response.structuredContent
                assert result["state"] == "publication_unavailable" and result["complete"] == complete
                assert result["reason"] == ("not_visible" if complete else "discovery_incomplete")
                assert not {"domain","records","assets","graph","choices","document"} & set(result)
            assert before == (len(api.gets),len(api.queries))
    asyncio.run(run())
