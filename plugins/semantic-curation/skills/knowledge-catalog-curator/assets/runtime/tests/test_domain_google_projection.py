"""Check optional BigQuery table planning, verified restore and graph pages on a simulated Google transport."""

import asyncio
import copy
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_domain_google_import import PROJECT, REGION, Cloud
from test_predicate_notes import TOPIC, apply, seed
from test_schema_publication import add_loop, sample

from knowledge_catalog import domain_create, domain_provider, domain_server
from knowledge_catalog.domain_google_import import import_google, rows_digest, wire_row
from knowledge_catalog.domain_google_projection import SCHEMA, TABLE, project_snapshot, read_google_projection
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError


def test_reflexive_relations_and_unreviewed_topics_have_distinct_readings():
    bundle = sample()
    bundle.update(topic_id="trial", analysis_revision=4)
    add_loop(bundle, 0, "worker")
    add_loop(bundle, 1, "router")
    manifest, rows = project_snapshot("tools", 6, "project", "dataset", {"trial": bundle})
    assert manifest["topics"]["trial"] == {"revision": 4, "status": "published"}
    assert any(r["from_id"] == r["to_id"] == "worker" and r["in_diagram"] is False for r in rows)
    assert any(r["concept_id"] == "router" and r["kind"] == "omission" for r in rows)
    del bundle["model"]["schema_review"]
    draft, empty = project_snapshot("tools", 6, "project", "dataset", {"trial": bundle})
    assert draft["topics"]["trial"] == {"revision": 4, "status": "unreviewed"} and empty == []


def publish(store, cloud, domain, *, include):
    model, registry, base = seed(store, domain)
    topic_rev = apply(store, domain, base, {**model, "predicate_registry": registry})
    store.domain_action(domain, "review", topic_rev)
    store.domain_action(domain, "publish", topic_rev + 1)
    args = {"owner_name": "QA", "include_published_projection": include, "session": cloud}
    preview = import_google(store, domain, PROJECT, REGION, **args)
    receipt = import_google(store, domain, PROJECT, REGION, confirmation=preview["confirmation"], **args)
    return topic_rev, receipt


@pytest.mark.parametrize("include", [False, True])
def test_reader_and_restore_keep_projection_opt_in(tmp_path, monkeypatch, include):
    store, cloud = DomainStore(tmp_path / "base.sqlite3"), Cloud()
    monkeypatch.setattr(domain_create, "can_create", lambda *a: True)
    topic, receipt = publish(store, cloud, "library", include=include)
    rev = receipt["revision"]
    assert ("published_projection" in receipt) == (TABLE in receipt["counts"]) == include
    target = DomainStore(tmp_path / "restored.sqlite3")
    restore_google(target, receipt, session=cloud)

    def query(**kwargs):
        return read_google_projection(target, "library", rev, receipt, session=cloud, **kwargs)

    index = query()
    assert index["rows"] == [{"topic_id": TOPIC, "revision": topic, "status": "published"}]
    assert index["origin"] == (
        "verified_bigquery_table" if include else "derived_from_verified_legacy_snapshot"
    )
    args = {"layer": "graph", "topic_id": TOPIC, "topic_revision": topic, "predicate": "issues", "limit": 1}
    first, second = query(**args), query(**args, offset=1)
    assert first["total"] == 2 and first["next_offset"] == 1 and second["next_offset"] is None
    assert first["rows"][0]["to_id"] != second["rows"][0]["to_id"]
    for page in (first, second):
        assert {n["concept_id"] for n in page["nodes"]} == {"branch", page["rows"][0]["to_id"]}
    assert query(**{**args, "predicate": "unknown"})["nodes"] == []
    with pytest.raises(ValueError, match="topic or its revision"):
        query(**{**args, "topic_revision": rev})
    with pytest.raises(ValueError, match="Google identity"):
        read_google_projection(target, "library", rev, {**receipt, "uid": "wrong"}, session=cloud)


@pytest.mark.parametrize("legacy", [True, False])
def test_announced_projection_failures_roll_back(tmp_path, monkeypatch, legacy):
    from knowledge_catalog import domain_google_completion

    if legacy:
        monkeypatch.setattr(domain_google_completion, "planned", lambda *args: False)
    cloud = Cloud()
    monkeypatch.setattr(domain_create, "can_create", lambda *a: True)
    topic, receipt = publish(DomainStore(tmp_path / "base.sqlite3"), cloud, "library", include=True)
    target = DomainStore(tmp_path / "target.sqlite3")
    target.request_domain("neighbor", "Keep this domain")
    original = target.list_domains()
    ds = receipt["resource"].rsplit("/", 1)[-1]
    table, rows = cloud.tables[ds, TABLE]
    no_declaration = copy.deepcopy(receipt)
    del no_declaration["published_projection"]
    for field in ("row_sha256", "tables", "counts"):
        del no_declaration[field][TABLE]
    with pytest.raises(CatalogError, match="identity"):
        restore_google(target, no_declaration, session=cloud)
    for field, value, message in [
        ("topic_revision", topic - 1, "materialized projection"),
        ("domain_id", "neighbor", "another domain or revision"),
        ("topic_id", "another", "materialized projection"),
        ("domain_revision", 3, "another domain or revision"),
    ]:
        old = rows[0][field]
        rows[0][field] = value
        altered = copy.deepcopy(receipt)
        forged = rows_digest(wire_row(SCHEMA, r) for r in rows)
        altered["row_sha256"][TABLE] = altered["published_projection"]["row_sha256"] = forged
        try:
            with pytest.raises((ValueError, CatalogError), match=message if legacy else "completion marker"):
                restore_google(target, altered, session=cloud)
        finally:
            rows[0][field] = old
        assert target.list_domains() == original
    unknown = copy.deepcopy(receipt)
    unknown["published_projection"]["version"] = "v9"
    with pytest.raises(ValueError, match="Unsupported"):
        restore_google(target, unknown, session=cloud)
    del cloud.tables[ds, TABLE]
    with pytest.raises(CatalogError, match="HTTP 404"):
        restore_google(target, receipt, session=cloud)
    assert target.list_domains() == original


def test_projection_mcp_stdio(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=[__file__, "serve", str(tmp_path)],
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
        )
        async with stdio_client(params) as (reader, writer), ClientSession(reader, writer) as client:
            await client.initialize()
            seed_info = json.loads((tmp_path / "fixture.json").read_text())
            receipt = seed_info["receipt"]
            base = {"domain_id": "library", "expected_revision": receipt["revision"], "receipt": receipt}
            read = await client.call_tool(
                "read_google_published_ontology",
                {
                    **base,
                    "layer": "graph",
                    "topic_id": TOPIC,
                    "topic_revision": seed_info["topic"],
                    "predicate": "issues",
                    "limit": 1,
                },
            )
            assert not read.isError and read.structuredContent["total"] == 2
            assert len(read.structuredContent["nodes"]) == 2
            bad = await client.call_tool("read_google_published_ontology", {**base, "domain_id": "neighbor"})
            assert bad.isError
            planned = await client.call_tool(
                "prepare_google_publication",
                {
                    "domain_id": "library",
                    "project": PROJECT,
                    "location": REGION,
                    "expected_revision": seed_info["current_revision"],
                    "include_published_projection": True,
                },
            )
            assert not planned.isError and planned.structuredContent["mode"] == "offline"
            assert planned.structuredContent["planned_projection"]["version"] == "v1"

    asyncio.run(run())


if __name__ == "__main__" and sys.argv[1] == "serve":
    folder = Path(sys.argv[2])
    os.environ["KC_HOME"] = str(folder)
    store = DomainStore(domain_server.default_db())
    cloud = Cloud()
    with (
        patch.object(domain_create, "can_create", return_value=True),
        patch.object(domain_provider, "google_session", return_value=cloud),
    ):
        topic, receipt = publish(store, cloud, "library", include=True)
        (folder / "fixture.json").write_text(
            json.dumps(
                {
                    "topic": topic,
                    "receipt": receipt,
                    "current_revision": store.open_domain("library")["domain"]["revision"],
                }
            )
        )
        domain_server.main(["stdio"])
