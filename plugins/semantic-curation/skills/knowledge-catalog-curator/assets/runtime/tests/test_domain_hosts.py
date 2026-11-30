"""Exercise transport discovery, scoped calls, widget retrieval and operator authentication."""

import asyncio
import base64
import io
import json
import os
import socket
import sys
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import jwt
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from pypdf import PdfReader

from knowledge_catalog import __version__
from knowledge_catalog.domain_oauth import SCOPE, cloud_settings
from knowledge_catalog.domain_server import LEGACY_RESOURCE, RESOURCE, make_mcp
from knowledge_catalog.domains import DomainStore


async def check_protocol(reader, writer, *, hosted=False):
    async with ClientSession(reader, writer) as session:
        initialized = await session.initialize()
        assert initialized.serverInfo.name == "Knowledge Catalog Domains"
        assert initialized.capabilities.extensions["openai/mentions"] == {"searchTool": "mention_domains"}
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        for tool in tools.values():
            schemes = (tool.meta or {}).get("securitySchemes")
            assert schemes == ([{"type": "oauth2", "scopes": [SCOPE]}] if hosted else None)
        assert set(tools) == {
            "mention_domains",
            "list_domains",
            "list_catalog_projects",
            "assign_domain_home",
            "publish_google_snapshot",
            "get_domain_reader_references",
            "list_google_publication_recoveries",
            "recover_google_publication",
            "open_domain",
            "review_domain_content",
            "preview_domain_approval",
            "apply_domain_approval",
            "read_domain_quality",
            "lookup_domain_glossary",
            "preview_glossary_support",
            "apply_glossary_support",
            "request_domain",
            "domain_action",
            "catalog_capabilities",
            "domain_context",
            "prepare_catalog_skill",
            "explore_knowledge",
            "published_domain",
            "list_google_domains",
            "google_mcp_status",
            "google_mcp_entry",
            "read_google_data_scans",
            "read_google_lineage",
            "read_google_glossary",
            "read_google_data_product",
            "create_google_domain",
            "google_domain_creation_status",
            "build_domain_plugin",
            "crawl_domain_documents",
            "discover_domain_documents",
            "list_ontology_topics",
            "ontology_source_manifest",
            "stage_source_ontology",
            "stage_ontology_alignment",
            "preview_domain_ontology",
            "apply_domain_ontology",
            "read_domain_ontology",
            "export_domain_ontology",
            "capture_discovered_documents",
            "read_domain_document",
            "preview_semantic_changes",
            "apply_semantic_changes",
            "compare_domains",
            "prepare_google_publication",
            "read_google_published_ontology",
            "read_google_domain_content",
            "export_domain_report",
            "read_catalog_skill",
        }
        assert tools["list_domains"].meta["ui"]["resourceUri"] == RESOURCE
        assert RESOURCE == f"ui://kc/domain-workspace-{__version__}.html"
        for name in ("list_domains", "open_domain", "compare_domains", "export_domain_report"):
            assert (
                tools[name].meta["openai/outputTemplate"] == tools[name].meta["ui"]["resourceUri"] == RESOURCE
            )
        resources = {str(r.uri) for r in (await session.list_resources()).resources}
        assert RESOURCE in resources and LEGACY_RESOURCE not in resources
        assert tools["export_domain_ontology"].meta["ui"]["resourceUri"] == RESOURCE
        assert tools["list_domains"].meta["openai/ui"]["entrypoints"] == [
            {"type": "global"},
            {"type": "thread"},
        ]
        assert tools["list_domains"].title == "Knowledge Catalog domains"
        assert {p.name for p in (await session.list_prompts()).prompts} == {
            "catalog-open", "catalog-project", "catalog-view", "compare_domain_inventories", "improve_domain", "curate_topic_ontology"
        }
        legacy = await session.get_prompt("mejorar_dominio", {"domain_id": "ventas", "objetivo": "Precisar el término"})
        assert "Improve domain ventas" in legacy.messages[0].content.text
        assert "Precisar el término" in legacy.messages[0].content.text
        assert tools["mention_domains"].annotations.readOnlyHint is True
        assert tools["mention_domains"].meta["ui"]["visibility"] == ["app"]
        assert "domain_id" in tools["domain_action"].inputSchema["required"]
        assert tools["get_domain_reader_references"].annotations.readOnlyHint and not tools["get_domain_reader_references"].annotations.openWorldHint
        assert tools["review_domain_content"].annotations.readOnlyHint
        assert not tools["preview_domain_approval"].annotations.readOnlyHint
        assert not tools["apply_domain_approval"].annotations.readOnlyHint
        assert not tools["recover_google_publication"].annotations.readOnlyHint and tools["recover_google_publication"].annotations.openWorldHint
        assert tools["list_google_publication_recoveries"].annotations.readOnlyHint and not tools["list_google_publication_recoveries"].annotations.openWorldHint
        assert "approval_filter" in tools["export_domain_report"].inputSchema["properties"]
        assert tools["google_mcp_status"].annotations.readOnlyHint is True
        assert tools["google_mcp_entry"].annotations.openWorldHint is True
        scans = tools["read_google_data_scans"]
        assert scans.annotations.readOnlyHint and scans.annotations.openWorldHint
        assert set(scans.inputSchema["required"]) == {"domain_id", "expected_revision"}
        lineage = tools["read_google_lineage"]
        assert lineage.annotations.readOnlyHint and lineage.annotations.openWorldHint
        assert set(lineage.inputSchema["required"]) == {"domain_id", "expected_revision"}
        assert lineage.inputSchema["properties"]["direction"]["enum"] == ["upstream", "downstream"]
        assert (await session.call_tool("read_google_lineage", {"domain_id": "unknown", "expected_revision": 1})).isError
        for name in ("read_google_glossary", "read_google_data_product"):
            assert tools[name].annotations.readOnlyHint and tools[name].annotations.openWorldHint
            assert set(tools[name].inputSchema["required"]) == {"domain_id", "expected_revision", "source_id"}
        assert tools["read_google_published_ontology"].annotations.readOnlyHint is True
        assert tools["read_google_published_ontology"].annotations.openWorldHint is True
        assert tools["read_google_domain_content"].annotations.readOnlyHint
        assert tools["read_google_domain_content"].annotations.openWorldHint
        assert set(tools["google_mcp_entry"].inputSchema["required"]) == {"domain_id", "source_id"}
        for tool in ("google_mcp_entry", "google_mcp_status"):
            transport = tools[tool].inputSchema["properties"]["transport"]
            assert transport["default"] == "rest" and transport["enum"] == ["rest", "managed_mcp"]
        assert not tools["create_google_domain"].annotations.readOnlyHint
        assert not tools["create_google_domain"].annotations.destructiveHint
        assert tools["google_domain_creation_status"].annotations.readOnlyHint
        assert "expected_revision" in tools["domain_action"].inputSchema["required"]
        report_tool = tools["export_domain_report"]
        assert report_tool.annotations.readOnlyHint and report_tool.annotations.openWorldHint
        assert "source" in report_tool.inputSchema["properties"]
        assert set(report_tool.inputSchema["required"]) == {"domain_id", "expected_revision"}
        assert (await session.call_tool("list_domains", {})).structuredContent == {"domains": []}
        assert (await session.call_tool("request_domain", {"id": "ventas", "title": "Ventas"})).isError
        picker = await session.call_tool("list_domains", {"view": "projects"})
        assert picker.structuredContent == {"domains": [], "directory_view": "projects"}
        assert tools["list_catalog_projects"].inputSchema["properties"]["discover"]["default"] is True
        projects = await session.call_tool("list_catalog_projects", {"discover": False})
        assert not projects.isError and "projects" in projects.structuredContent
        project_home = {"project": "demo-project", "location": "us-central1"}
        created = await session.call_tool("request_domain", {"id": "ventas", "title": "Ventas", **project_home})
        mentions = await session.call_tool("mention_domains", {"query": "ven"})
        assert mentions.content == [] and not mentions.isError
        (link,) = mentions.structuredContent["items"]
        assert link["type"] == "resource_link" and link["name"] == "ventas"
        assert link["uri"] == "kc-domain://catalog/ventas"
        header = await session.read_resource(link["uri"])
        assert json.loads(header.contents[0].text) == {"id": "ventas", "title": "Ventas"}
        assert created.structuredContent["domain"]["id"] == "ventas"
        section = await session.call_tool("open_domain", {"domain_id": "ventas", "view": "glossary"})
        assert section.structuredContent["workspace_view"] == "glossary"
        assert section.structuredContent["domain"]["id"] == "ventas"
        assert (await session.call_tool("open_domain", {"domain_id": "ventas", "view": "glossary",
                                                       "topic_id": "unrelated"})).isError
        linked = await session.call_tool(
            "request_domain", {"id": "pedidos", "title": "Pedidos", "parent_id": "ventas",
                               "project": "orders-project", "location": "europe-west1"}
        )
        assert linked.structuredContent["domain"]["project"] == "orders-project"
        filtered = await session.call_tool("list_domains", {"project": "orders-project"})
        wrong_region = await session.call_tool("list_domains", {"project":"orders-project","location":"us-west4"})
        assert wrong_region.structuredContent == {"project":"orders-project","location":"us-west4","domains":[]}
        assert (await session.call_tool("list_domains", {"location":"us-west4"})).isError
        assert filtered.structuredContent["project"] == "orders-project"
        assert [d["id"] for d in filtered.structuredContent["domains"]] == ["pedidos"]
        empty = await session.call_tool("list_domains", {"project": "empty-project"})
        assert empty.structuredContent == {"domains": [], "project": "empty-project"}
        preview = await session.call_tool("publish_google_snapshot", {"domain_id": "pedidos", "expected_revision": 1})
        assert preview.structuredContent["target"].startswith("projects/orders-project/locations/europe-west1/entryGroups/")
        assert linked.structuredContent["domain"]["parent_origin"] == "editorial"
        assert linked.structuredContent["domain"]["parent_id"] == "ventas"
        detached = await session.call_tool(
            "domain_action",
            {
                "domain_id": "pedidos",
                "action": "update",
                "expected_revision": 1,
                "payload": {"parent_id": None},
            },
        )
        assert detached.structuredContent["domain"]["parent_id"] is None
        assert (await session.call_tool("open_domain", {"domain_id": "otro"})).isError
        revision = created.structuredContent["domain"]["revision"]
        report_args = {"domain_id": "ventas", "expected_revision": revision}
        report = await session.call_tool("export_domain_report", report_args)
        assert not report.isError
        pdf = base64.b64decode(report.meta["content_base64"], validate=True)
        assert pdf.startswith(b"%PDF-")
        assert report.structuredContent == {
            "domain_id": "ventas", "revision": revision, "filename": f"ventas-r{revision}-report.pdf",
            "size_bytes": len(pdf), "content_type": "application/pdf", "source": "workspace",
            "approval_filter": "approved", "approval_filtered": True, "pending_definitions": 0,
            "context_review": {"approved": 0, "pending": 0, "status": "empty"},
        }
        assert json.loads(report.content[0].text) == report.structuredContent
        report_text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages).casefold()
        assert "ventas" in report_text and "pedidos" not in report_text
        assert (await session.call_tool("export_domain_report", {**report_args, "expected_revision": 0})).isError
        assert (await session.call_tool("export_domain_report", {**report_args, "domain_id": "absent"})).isError
        for action in ("review", "publish"):
            updated = await session.call_tool(
                "domain_action", {"domain_id": "ventas", "action": action, "expected_revision": revision}
            )
            revision = updated.structuredContent["domain"]["revision"]
        archive = await session.call_tool("build_domain_plugin", {"domain_id": "ventas"})
        assert archive.structuredContent["revision"] == revision
        assert archive.meta["content_base64"].startswith("UEs")
        assert "content_base64" not in archive.structuredContent and "UEs" not in archive.content[0].text
        destination = {"domain_id": "ventas"}
        plan = await session.call_tool("prepare_google_publication", {**destination, "expected_revision": revision})
        assert plan.structuredContent["domain_id"] == "ventas"
        assert plan.structuredContent["target"] == "projects/demo-project/locations/us-central1/dataDomains/ventas"
        assert plan.structuredContent["gates"]["currentRevisionPublished"] is True
        assert plan.structuredContent["gates"]["projectAndLocationWriteEnabled"] is False
        assert plan.meta["content_base64"].startswith("UEs") and "content_base64" not in plan.structuredContent
        stale = await session.call_tool("prepare_google_publication", {**destination, "expected_revision": revision - 1})
        assert stale.isError
        resource = (await session.read_resource(RESOURCE)).contents[0]
        for saved_uri in (
            LEGACY_RESOURCE, "ui://kc/domain-workspace-0.7.1.html", "ui://kc/domain-workspace-0.8.0.html",
            "ui://kc/domain-workspace-0.9.0.html", "ui://kc/domain-workspace-0.40.0.html",
            "ui://kc/domain-workspace-0.54.0.html",
            "ui://kc/domain-workspace-0.53.1.html",
            "ui://kc/domain-workspace-0.53.0.html",
            "ui://kc/domain-workspace-0.52.0.html",
            "ui://kc/domain-workspace-0.51.0.html",
            "ui://kc/domain-workspace-0.50.0.html",
            "ui://kc/domain-workspace-0.49.0.html",
            "ui://kc/domain-workspace-0.48.0.html",
            "ui://kc/domain-workspace-0.47.0.html",
            "ui://kc/domain-workspace-0.46.0.html",
            "ui://kc/domain-workspace-0.45.0.html",
            "ui://kc/domain-workspace-0.44.0.html",
            "ui://kc/domain-workspace-0.43.0.html",
            "ui://kc/domain-workspace-0.42.0.html",
            "ui://kc/domain-workspace-0.41.0.html",
        ):
            saved = (await session.read_resource(saved_uri)).contents[0]
            assert str(saved.uri) == saved_uri
            assert (saved.mimeType, saved.meta, saved.text) == (
                resource.mimeType,
                resource.meta,
                resource.text,
            )
        assert resource.mimeType == "text/html;profile=mcp-app"
        assert resource.meta["ui"]["csp"]["connectDomains"] == []
        assert "KC_DOMAIN_BRIDGE" not in resource.text and "KC_DOMAIN_APP" not in resource.text
        assert 'name="kc-domain-workspace"' in resource.text and "catalogHost" in resource.text
        assert "/api/tool" not in resource.text


def test_scoped_stdio(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "knowledge_catalog.domain_server"],
            env={**os.environ, "KC_HOME": str(tmp_path)},
        )
        async with stdio_client(params) as (reader, writer):
            await check_protocol(reader, writer)

    asyncio.run(run())


@contextmanager
def http_service(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        svc = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=svc.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not svc.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    pytest.fail("HTTP server failed to start")
                time.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            svc.should_exit = True
            thread.join(5)


def test_cloud_entrypoint_uses_operator_auth_selection(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from knowledge_catalog import domain_server, google_identity

    monkeypatch.setenv("KC_HOME", str(tmp_path))
    monkeypatch.delenv("KC_GOOGLE_AUTH", raising=False)
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.setattr(google_identity, "_gcloud_path", lambda: "/sdk/gcloud")
    monkeypatch.setattr("knowledge_catalog.domain_oauth.cloud_settings", lambda env: {})
    service = Mock()
    monkeypatch.setattr(domain_server, "make_mcp", lambda *args, **kwargs: service)
    domain_server.main(["cloud"])
    service.run.assert_called_once_with("streamable-http")
    assert google_identity.google_auth_mode() == "gcloud"


def test_cloud_protocol_and_operator_boundaries(tmp_path):
    env = {
        "KC_HOME": str(tmp_path),
        "KC_OAUTH_RESOURCE": "https://catalog.example.test/mcp",
        "KC_OAUTH_ISSUER": "https://accounts.example.test",
        "KC_OAUTH_SUBJECT": "operator",
        "KC_OAUTH_JWKS_URL": "https://accounts.example.test/jwks",
    }
    with pytest.raises(ValueError, match="KC_OAUTH_SUBJECT"):
        cloud_settings({**env, "KC_OAUTH_SUBJECT": ""})
    settings = cloud_settings(env)
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    # Only public key discovery is replaced. The verifier still validates each signed JWT.
    settings["token_verifier"].keys = SimpleNamespace(
        get_signing_key_from_jwt=lambda token: SimpleNamespace(key=signing_key.public_key()),
    )

    def token(**overrides):
        claims = {
            "iss": env["KC_OAUTH_ISSUER"],
            "aud": env["KC_OAUTH_RESOURCE"],
            "sub": env["KC_OAUTH_SUBJECT"],
            "scope": SCOPE,
            "client_id": "chat",
            "exp": int(time.time()) + 120,
            **overrides,
        }
        return jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "test"})

    async def run(address):
        async with httpx.AsyncClient(headers={"Host": "catalog.example.test"}, trust_env=False) as client:
            challenge = await client.post(address + "/mcp")
            assert (
                challenge.status_code == 401 and "resource_metadata" in challenge.headers["WWW-Authenticate"]
            )
            meta = await client.get(address + "/.well-known/oauth-protected-resource/mcp")
            assert meta.json()["resource"] == env["KC_OAUTH_RESOURCE"]
            assert meta.json()["authorization_servers"] == [env["KC_OAUTH_ISSUER"]]
            for args in ({"sub": "different-operator"}, {"aud": "other-resource"}, {"exp": 10}):
                response = await client.post(
                    address + "/mcp", headers={"Authorization": "Bearer " + token(**args)}
                )
                assert response.status_code == 401
            response = await client.post(
                address + "/mcp", headers={"Authorization": "Bearer " + token(scope="other")}
            )
            assert response.status_code == 403
            client.headers["Authorization"] = "Bearer " + token()
            async with streamable_http_client(address + "/mcp", http_client=client) as (reader, writer, _):
                await check_protocol(reader, writer, hosted=True)

    app = make_mcp(DomainStore(tmp_path / "cloud.sqlite3"), **settings).streamable_http_app()
    with http_service(app) as address:
        asyncio.run(run(address))
