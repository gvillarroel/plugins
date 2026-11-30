"""Exercise Google snapshot publication through the public MCP with replayed REST services."""

import asyncio
from urllib.parse import urlsplit

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from test_domain_google_entries import Catalog
from test_domain_google_import import PROJECT, REGION, Cloud, Reply

from knowledge_catalog import domain_google_entries, domain_provider
from knowledge_catalog.domain_server import make_mcp
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.workflow import Workflow


class SnapshotCloud(Cloud):
    def __init__(self):
        super().__init__()
        self.catalog = Catalog(PROJECT, "123456789")
        self.calls = []

    def request(self, method, url, **kwargs):
        path = urlsplit(url).path
        self.calls.append((method, path))
        if any(part in path for part in ("/entryGroups", "/entryTypes", "/aspectTypes")):
            reply = self.catalog.request(self, dict(method=method, url=url, body=kwargs.get("json")), missing=True)
            return Reply(reply or {}, 200 if reply is not None else 404)
        return super().request(method, url, **kwargs)


@pytest.mark.parametrize("bound", [True, False], ids=["formal-data-domain", "editorial-entry-group"])
def test_mcp_publication_pins_scope_revision_options_and_receipt(tmp_path, monkeypatch, bound):
    store = DomainStore(tmp_path / "workspace.db")
    Workflow(tmp_path).configure(project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True)
    cloud = SnapshotCloud()
    binding = f"projects/{PROJECT}/locations/{REGION}/dataDomains/existing"
    cloud.domains[binding] = {"name": binding, "uid": "original-uid"}
    monkeypatch.setattr(domain_provider, "domain_context", lambda name: cloud.domains[name])
    monkeypatch.setattr(domain_provider, "google_session", lambda project: cloud)
    monkeypatch.setattr(domain_google_entries, "google_session", lambda project: cloud)
    name = "publish_google_snapshot"

    async def scenario():
        async with create_connected_server_and_client_session(make_mcp(store)) as client:
            async def call(tool, args):
                result = await client.call_tool(tool, args)
                assert not result.isError, result.content
                return result.structuredContent

            async def rejects(args, words):
                result = await client.call_tool(name, args)
                assert result.isError and words in result.content[0].text, result

            home = {"project": PROJECT, "location": REGION}
            await call("request_domain", dict(id="local", title="Local", binding=binding if bound else "", **home))
            await call("request_domain", dict(id="other", title="Other", **home))
            await call("domain_action", dict(domain_id="local", expected_revision=1, action="add",
                                             payload=dict(kind="glossary", id="word", title="Pending word")))
            scoped = dict(domain_id="local", expected_revision=2, **home)
            default = await call(name, scoped)
            mode = "data_domain" if bound else "entry_group"
            assert default["scope_mode"] == mode and default["native_entries"] is (not bound)
            if bound:
                assert default["target"] == binding and default["gates"]["verifiedLocalGoogleUid"] == "original-uid"
            else:
                assert default["target"].startswith(f"projects/{PROJECT}/locations/{REGION}/entryGroups/kc-local-r2-")
            assert "planned_projection" not in default
            options = dict(scoped, native_entries=True, include_published_projection=True)
            plan = await call(name, options)
            archive = await call("prepare_google_publication", dict(options, scope_mode=mode))
            assert archive["confirmation"] == plan["confirmation"] != default["confirmation"]
            assert archive["target"] == plan["target"] and "planned_projection" in archive
            confirmed = dict(options, confirmation=plan["confirmation"])
            await rejects(dict(confirmed, domain_id="other", expected_revision=1), "confirmation")
            await rejects(dict(confirmed, expected_revision=1), "revision changed")
            await rejects(dict(confirmed, project="different-project"), "belongs to Google project")
            await rejects(dict(confirmed, location="europe-west1"), "belongs to Google project")
            await rejects(dict(confirmed, include_published_projection=False), "confirmation")
            if bound:
                await rejects(dict(confirmed, native_entries=False), "confirmation")
            assert not cloud.calls, "preview and rejected attempts must remain offline"

            # Preview only knows completed local receipts. A remote collision is checked on apply.
            occupied = domain_google_entries.group_name(PROJECT, REGION, "local", 2, "f" * 24)
            occupied = occupied.replace("projects/" + PROJECT + "/", "projects/123456789/")
            cloud.catalog.resources[occupied] = {"name": occupied, "uid": "foreign-uid", "labels": {}}
            await rejects(confirmed, "foreign or differently versioned")
            assert all(method == "GET" for method, _ in cloud.calls)
            assert cloud.catalog.resources.pop(occupied)["uid"] == "foreign-uid"
            if bound:
                cloud.domains[binding]["uid"] = "replaced-uid"
                await rejects(confirmed, "UID does not match")
                assert all(method == "GET" for method, _ in cloud.calls)
                cloud.domains[binding]["uid"] = "original-uid"

            saved = await call(name, confirmed)
            assert saved["mode"] == "published" and saved["scope_mode"] == mode
            assert saved["project"] == PROJECT and saved["location"] == REGION
            assert saved["resource"] == plan["resource"] and saved["confirmation"] == plan["confirmation"]
            assert saved["published_projection"] == plan["planned_projection"]
            assert saved["native_entries"]["verified_counts"] == {"approved": 0, "pending": 1}
            if bound:
                assert saved["binding"] == binding and saved["uid"] == "original-uid"
                assert saved["assignment"].startswith(binding + "/bindings/")
            else:
                assert saved["entry_group"] == plan["target"] and saved["entry_group_uid"]
            after = list(cloud.calls)
            assert (await call(name, confirmed))["mode"] == "previously_published"
            conflict = await call(name, dict(options, include_published_projection=False))
            assert conflict["gates"]["nativeIndexConflict"] == {
                "resource": plan["resource"], "include_published_projection": True,
            }
            await rejects(dict(options, include_published_projection=False, confirmation=conflict["confirmation"]),
                          "native entry index")
            assert cloud.calls == after
            rows = await call("read_google_domain_content", dict(domain_id="local", status="pending", kind="glossary"))
            assert [row["label"] for row in rows["rows"]] == ["Pending word"]
            info = (await call("open_domain", {"domain_id": "local"}))["domain"]
            assert info["google_snapshot_revision"] == 2 and info["storage"]["state"] == "at_google_revision"
            verify = info["storage"]["verification"]
            backed = await call(verify["tool"], verify["arguments"])
            assert (backed["dataset"], backed["row_sha256"]) == (saved["resource"], info["storage"]["editorial_row_sha256"])
            wrong = await client.call_tool(verify["tool"], {**verify["arguments"], "domain_id": "other"})
            assert wrong.isError and "confirmation" in wrong.content[0].text
            assert "google_snapshot_revision" not in (await call("open_domain", {"domain_id": "other"}))["domain"]

    asyncio.run(scenario())
