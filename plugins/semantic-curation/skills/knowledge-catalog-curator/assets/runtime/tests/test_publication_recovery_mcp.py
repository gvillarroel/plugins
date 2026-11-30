"""Run the advertised recovery action through the domain MCP without granting Google write access."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from test_domain_google_import import PROJECT, REGION, Reply
from test_domain_storage import workspace as workspace
from test_publication_completion import marker_post, setup

from knowledge_catalog import domain_google_completion as completion
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_recovery import recover_publication
from knowledge_catalog.domain_server import make_mcp
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError


def interrupt(api, did, revision, monkeypatch):
    preview = api["publish_google_snapshot"](did, revision)
    def stopped(*args):
        raise RuntimeError("Lost connection before the local commit.")
    with monkeypatch.context() as patch:
        patch.setattr(completion, "record", stopped)
        with pytest.raises(RuntimeError, match="local commit"):
            api["publish_google_snapshot"](did, revision, confirmation=preview["confirmation"])


def test_native_recovery_action_keeps_google_readonly_and_pending_edits_intact(workspace, monkeypatch):
    store, api, cloud = workspace
    store.request_domain("demo", "Demo", project=PROJECT, location=REGION)
    store.request_domain("neighbor", "Demo", project="another-project", location=REGION)
    interrupt(api, "demo", 1, monkeypatch)
    store.domain_action("demo", "add", 1, {"kind": "glossary", "id": "later", "title": "Pending definition"})
    calls = len(cloud.calls)

    async def scenario():
        async with create_connected_server_and_client_session(make_mcp(store)) as client:
            async def call(tool, args):
                result = await client.call_tool(tool, args)
                assert not result.isError, result.content
                return result.structuredContent
            opened = await call("open_domain", {"domain_id": "demo"})
            pending = opened["domain"]["storage"]["publication_recovery"]
            candidate, = pending["candidates"]
            assert candidate["revision"] == 1 and candidate["scope_uid"] and pending["total"] == 1
            action = candidate["action"]
            args = action["arguments"]
            for wrong in ({"domain_id": "neighbor"}, {"project": "another-project"}, {"location": "us-east4"},
                          {"expected_confirmation": "f" * 64}, {"expected_scope_uid": "neighbor-uid"}, {"expected_revision": 2}):
                assert (await client.call_tool(action["tool"], {**args, **wrong})).isError
            assert len(cloud.calls) == calls
            result = await call(action["tool"], args)
            assert result["state"] == "recovered" and result["origin"] == "verified_google_completion_marker"
            assert result["resource"] == candidate["resource"] and result["scope_uid"] == candidate["scope_uid"]
            verified_calls = len(cloud.calls)
            assert verified_calls > calls and all(method == "GET" for method, _ in cloud.calls[calls:])
            again = await call(action["tool"], args)
            assert again["state"] == "already_recorded" and again["origin"] == "registered_publication_receipt"
            assert len(cloud.calls) == verified_calls
            info = (await call("open_domain", {"domain_id": "demo"}))["domain"]["storage"]
            assert info["state"] == "local_ahead" and "publication_recovery" not in info
            assert (await call("review_domain_content", {"domain_id":"demo", "expected_revision":2, "status":"pending"}))["total"] == 1
    asyncio.run(scenario())


def test_absence_denial_and_malformed_staging_remain_distinguishable(workspace, monkeypatch):
    store, api, cloud = workspace
    store.request_domain("demo", "Demo", project=PROJECT, location=REGION)
    actual = cloud.request
    with monkeypatch.context() as patch:
        patch.setattr(cloud, "request", lambda method,url,**k: Reply({},403) if marker_post(method,k) else actual(method,url,**k))
        preview = api["publish_google_snapshot"]("demo", 1)
        with pytest.raises(CatalogError, match="403"):
            api["publish_google_snapshot"]("demo", 1, confirmation=preview["confirmation"])
    with store._transaction(write=True) as conn:
        conn.execute("INSERT INTO google_import_receipts VALUES(?,?,?,?)",
                     ("demo", "private-foreign-target", "pending-completion/"+"f"*64, json.dumps({"receipt":[],"source":{}})))
    pending = api["open_domain"]("demo")["domain"]["storage"]["publication_recovery"]
    assert pending["total"] == 1 and pending["unverified_count"] == 1 and "private-foreign" not in str(pending)
    action = pending["candidates"][0]["action"]
    calls = len(cloud.calls)
    result = api[action["tool"]](**action["arguments"])
    assert result["state"] == "incomplete" and result["origin"] == "google_marker_not_found"
    assert len(cloud.calls) == calls+1 and cloud.calls[-1][0] == "GET"
    with monkeypatch.context() as patch:
        patch.setattr(cloud, "request", lambda *a,**k: Reply({},403))
        with pytest.raises(CatalogError, match="403"):
            api[action["tool"]](**action["arguments"])
    assert api["open_domain"]("demo")["domain"]["storage"]["google_revision"] is None


def test_recovery_listing_cursor_survives_recovering_first_page(workspace, monkeypatch):
    store, api, cloud = workspace
    store.request_domain("demo", "Demo", project=PROJECT, location=REGION)
    for revision in range(1,5):
        interrupt(api, "demo", revision, monkeypatch)
        if revision < 4:
            store.domain_action("demo", "update", revision, {"description": f"Revision {revision+1}"})
    calls = len(cloud.calls)
    preview = api["open_domain"]("demo")["domain"]["storage"]["publication_recovery"]
    assert [c["revision"] for c in preview["candidates"]] == [4,3,2] and preview["total"] == 4
    first = api["list_google_publication_recoveries"]("demo",PROJECT,REGION,limit=1)
    assert (first["domain_id"], first["project"], first["location"]) == ("demo", PROJECT, REGION)
    assert len(cloud.calls) == calls
    action = first["candidates"][0]["action"]
    assert api[action["tool"]](**action["arguments"])["state"] == "recovered"
    next_page = first["next_page"]
    second = api[next_page["tool"]](**next_page["arguments"])
    assert second["candidates"][0]["revision"] == 3 and second["total"] == 3


def test_formal_recovery_uses_the_native_domain_uid_and_get_only_transport(workspace, monkeypatch):
    store, api, cloud = workspace
    _, args = setup(store, "data_domain", cloud)
    with monkeypatch.context() as patch:
        def stop(*_):
            raise RuntimeError("interrupted")
        patch.setattr(completion, "record", stop)
        with pytest.raises(RuntimeError, match="interrupted"):
            import_google(store, "topic", **args)
    candidate, = api["list_google_publication_recoveries"]("topic", PROJECT, REGION)["candidates"]
    action = candidate["action"]["arguments"]
    with store._transaction() as conn:
        raw, = conn.execute("SELECT value FROM google_import_receipts WHERE step LIKE 'pending-completion/%'").fetchone()
    receipt = json.loads(raw)["receipt"]
    assert candidate["scope_mode"] == "data_domain" and candidate["scope_uid"] == receipt["uid"]
    calls = len(cloud.calls)
    with pytest.raises(ValueError, match="scope UID"):
        api["recover_google_publication"](**{**action, "expected_scope_uid": receipt["assignment_uid"]})
    assert len(cloud.calls) == calls
    with monkeypatch.context() as patch:
        def future_restore(scratch, value, *, session):
            session.request("POST", "https://example.invalid")
        patch.setattr("knowledge_catalog.domain_google_restore.restore_google", future_restore)
        with pytest.raises(CatalogError, match="only permits Google"):
            api["recover_google_publication"](**action)
    assert cloud.calls[calls:] and all(method == "GET" for method, _ in cloud.calls[calls:])
    assert api["open_domain"]("topic")["domain"]["storage"]["google_revision"] is None
    assert api["recover_google_publication"](**action)["state"] == "recovered"
    domain = api["open_domain"]("topic")["domain"]
    assert (domain["google_uid"], domain["storage"]["google_revision"]) == (receipt["uid"], 2)


def test_two_clients_recover_one_local_receipt_at_the_same_time(workspace, monkeypatch):
    from knowledge_catalog import domain_google_restore

    store, api, cloud = workspace
    store.request_domain("demo", "Demo", project=PROJECT, location=REGION)
    interrupt(api, "demo", 1, monkeypatch)
    candidate, = api["list_google_publication_recoveries"]("demo", PROJECT, REGION)["candidates"]
    args = candidate["action"]["arguments"]
    rendezvous = Barrier(2, timeout=10)
    real = domain_google_restore.restore_google
    def restore(*args, **kwargs):
        rendezvous.wait()
        return real(*args, **kwargs)
    monkeypatch.setattr(domain_google_restore, "restore_google", restore)
    calls = len(cloud.calls)
    with ThreadPoolExecutor(max_workers=2) as pool:
        clients = [DomainStore(store.path) for _ in range(2)]
        tasks = [pool.submit(recover_publication, client, **args, session=cloud) for client in clients]
        assert [t.result()["state"] for t in tasks] == ["recovered", "recovered"]
    assert cloud.calls[calls:] and all(method == "GET" for method, _ in cloud.calls[calls:])
    with store._transaction() as conn:
        assert conn.execute("SELECT count(*) FROM google_import_receipts WHERE step LIKE 'complete/%'").fetchone()[0] == 1
    assert api["list_google_publication_recoveries"]("demo", PROJECT, REGION)["total"] == 0
