"""Exercise both MCP downloads from a fresh or differently hosted profile using verified Google reads."""

import asyncio
import base64
import hashlib
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pypdf import PdfReader
from test_domain_google_import import PROJECT, REGION, Reply
from test_domain_ontology import apply, create_domain, documents, revision, stage
from test_domain_storage import workspace as workspace

from knowledge_catalog import domain_google_completion as completion
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_query import domain_report_from_source
from knowledge_catalog.domain_server import make_mcp
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError


def publish(workspace, monkeypatch, *, legacy=False, formal=False):
    store, _, cloud = workspace
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    stage(store)
    apply(store)
    with monkeypatch.context() as patch:
        if legacy:
            patch.setattr(completion, "planned", lambda *args: False)
        args = {"project": PROJECT, "location": REGION, "expected_revision": revision(store), "session": cloud,
                "scope_mode": "data_domain" if formal else "entry_group", "owner_name": "Owner" if formal else None,
                "native_entries": True}
        preview = import_google(store, "tools", **args)
        receipt = import_google(store, "tools", **args, confirmation=preview["confirmation"])
    scope = {"project": PROJECT, "location": REGION, "scope_uid": receipt["uid"] if formal else receipt["entry_group_uid"],
             "confirmation": receipt["confirmation"]}
    return cloud, receipt, scope


@pytest.mark.parametrize(("legacy", "homonym", "formal"), [(True, False, False), (False, True, False), (False, True, True)])
def test_mcp_downloads_use_portable_snapshot_without_inspecting_profile(workspace, monkeypatch, tmp_path, legacy, homonym, formal):
    cloud, receipt, scope = publish(workspace, monkeypatch, legacy=legacy, formal=formal)
    profile = DomainStore(tmp_path / "consumer" / "domains.db")
    if homonym:
        profile.request_domain("tools", "Different workspace", project="foreign-project", location="europe-west1")
    before = profile.list_domains()
    args = dict(domain_id="tools", expected_revision=receipt["revision"], receipt=receipt, source="google", portable_scope=scope)
    initial = len(cloud.calls)
    async def scenario():
        async with create_connected_server_and_client_session(make_mcp(profile)) as client:
            async def call(name, request):
                result = await client.call_tool(name, request)
                assert not result.isError, result.content
                origin = result.structuredContent["google_snapshot"]
                assert origin["receipt_source"] == "caller_supplied" and origin["confirmation"] == scope["confirmation"]
                assert (origin["domain_id"], origin["revision"], origin["project"], origin["location"], origin["scope_uid"]) == (
                    "tools", receipt["revision"], PROJECT, REGION, scope["scope_uid"])
                assert origin["local_revision"] is origin["newer_local_revision"] is None
                assert origin["confirmation_evidence"] == ("legacy_receipt_only" if legacy else "google_completion_marker")
                assert origin["catalog_index"]["entry_group_uid"] == receipt["native_entries"]["entry_group_uid"]
                data = base64.b64decode(result.meta["content_base64"], validate=True)
                assert len(data) == result.structuredContent["size_bytes"]
                assert hashlib.sha256(data).hexdigest() == result.structuredContent["artifact_sha256"]
                return BytesIO(data)
            with monkeypatch.context() as patch:
                def forbid_local(*args, **kwargs):
                    raise AssertionError("Portable export consulted the active profile")
                patch.setattr(profile, "_transaction", forbid_local)
                data = await call("export_domain_report", {**args, "approval_filter": "pending_changes"})
                pdf = PdfReader(data)
                text = " ".join(p.extract_text() for p in pdf.pages)
                assert "Task runtimes" in text and "Different workspace" not in text
                bundle = await call("export_domain_ontology", {**args, "topic_id": "task-runtimes", "include_documents": True})
                with ZipFile(bundle) as archive:
                    assert "captured-documents.json" in archive.namelist()
                    assert b"alpha-reference" in archive.read("source-coverage.json")
    asyncio.run(scenario())
    assert cloud.calls[initial:] and all(method == "GET" for method, _ in cloud.calls[initial:])
    assert profile.list_domains() == before


def test_portable_mismatch_or_refused_google_never_falls_back_to_local_bytes(workspace, monkeypatch, tmp_path):
    cloud, receipt, scope = publish(workspace, monkeypatch)
    profile = DomainStore(tmp_path / "consumer" / "domains.db")
    args = dict(domain_id="tools", expected_revision=receipt["revision"], receipt=receipt, source="google",
                portable_scope=scope, session=cloud)
    initial = len(cloud.calls)
    for field, bad in (("project","another-project"), ("location","us-east4"), ("scope_uid","other-uid"), ("confirmation","a"*64)):
        with pytest.raises(ValueError):
            domain_report_from_source(profile, **{**args,"portable_scope":{**scope,field:bad}})
    for diff in ({"source":"workspace"}, {"receipt":None}, {"domain_id":"other"}, {"expected_revision":receipt["revision"]+1}):
        with pytest.raises(ValueError):
            domain_report_from_source(profile, **{**args,**diff})
    foreign = deepcopy(receipt)
    foreign["native_entries"]["table_resource"] = "//bigquery.googleapis.com/projects/another-project/datasets/neighbor/tables/editorial_content_v1"
    with pytest.raises(ValueError):
        domain_report_from_source(profile, **{**args, "receipt":foreign})
    assert len(cloud.calls) == initial
    fake = deepcopy(receipt)
    fake["confirmation"] = "a" * 64
    fake["completion"] = completion.marker_pin(fake)
    with pytest.raises(CatalogError, match="completion marker"):
        domain_report_from_source(profile, **{**args, "receipt":fake, "portable_scope":{**scope,"confirmation":fake["confirmation"]}})
    downgrade = {k:v for k,v in receipt.items() if k not in {"completion_protocol","completion"}}
    with pytest.raises(CatalogError):
        domain_report_from_source(profile, **{**args, "receipt":downgrade})
    assert all(method == "GET" for method, _ in cloud.calls[initial:])
    monkeypatch.setattr(cloud,"request",lambda *args,**kwargs: Reply({},403))
    with pytest.raises(CatalogError, match="403"):
        domain_report_from_source(profile, **args)
    assert profile.list_domains()["domains"] == []
