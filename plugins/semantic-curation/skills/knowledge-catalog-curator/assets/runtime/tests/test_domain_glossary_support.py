import asyncio
import json
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_domain_glossary_lookup import capture
from test_domain_google_import import PROJECT, REGION, Cloud

from knowledge_catalog import domain_create
from knowledge_catalog.domain_cli import domain_path
from knowledge_catalog.domain_glossary_support import glossary_support_rows
from knowledge_catalog.domain_google_export import GLOSSARY_SUPPORT_SCHEMA
from knowledge_catalog.domain_google_import import import_google, rows_digest, wire_row
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore

pytest_plugins = ["test_domain_glossary_lookup"]


def test_mcp_preview_apply_and_open_exact_citation(domains, tmp_path):
    home = tmp_path / "stdio"
    target = domain_path(home)
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(domains.path)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)

    async def run():
        env = {
            **os.environ,
            "KC_HOME": str(home),
            "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
        }
        p = StdioServerParameters(
            command=sys.executable, args=["-m", "knowledge_catalog.domain_server"], env=env
        )
        async with stdio_client(p) as (read, write), ClientSession(read, write) as client:
            await client.initialize()

            async def call(name, **args):
                result = await client.call_tool(name, args)
                assert not result.isError
                return (
                    result.structuredContent
                    if result.structuredContent is not None
                    else json.loads(result.content[0].text)
                )

            scope = {"domain_id": "rail", "expected_revision": 3}
            pre = await call("preview_glossary_support", **scope, changes=[claim(domains)])
            receipt = await call("apply_glossary_support", **scope, proposal_id=pre["proposal_id"])
            assert receipt["applied_revision"] == 4
            result = await call("lookup_domain_glossary", domain_id="rail", expected_revision=4, query="SDK")
            citation = result["rows"][0]["supporting_passages"][0]
            opened = await call("read_domain_document", **citation["read_domain_document"])
            assert [(p["locator"], p["text"]) for p in opened["passages"]] == [
                (citation["locator"], citation["quote"])
            ]

    asyncio.run(run())


def claim(store, domain="rail"):
    tools = domain_tools(store)
    row = tools["lookup_domain_glossary"](domain, 3, "SDK")["rows"][0]
    cite = row["definition_citation"]
    quote = (
        "Rail freight (RF) moves goods." if domain == "rail" else "Risk factor (RF) changes a risk estimate."
    )
    passage = "p6" if domain == "rail" else "p3"
    return {
        "term_id": "sdk",
        "claim_id": "scope",
        "definition_sha256": row["definition_sha256"],
        "question": "What does the guide cover?",
        "witnesses": [
            {
                "domain_id": domain,
                "source_id": cite["source_id"],
                "sha256": cite["sha256"],
                "locator": passage,
                "quote": quote,
            }
        ],
    }


def commit(store, domain, rev, changes):
    api = domain_tools(store)
    plan = api["preview_glossary_support"](domain, rev, changes)
    return api["apply_glossary_support"](domain, rev, plan["proposal_id"])


def test_transactional_replay_and_scope(domains):
    api = domain_tools(domains)
    c = claim(domains)
    neighbor = claim(domains, "finance")
    with pytest.raises(ValueError, match="foreign_domain"):
        api["preview_glossary_support"]("rail", 3, [{**c, "witnesses": neighbor["witnesses"]}])
    with pytest.raises(ValueError, match="pinned_version_missing"):
        api["preview_glossary_support"](
            "rail", 3, [{**c, "witnesses": [{**neighbor["witnesses"][0], "domain_id": "rail"}]}]
        )
    initial = api["preview_glossary_support"]("rail", 3, [c])
    alternate = api["preview_glossary_support"]("rail", 3, [{**c, "claim_id": "parallel"}])
    with ThreadPoolExecutor(2) as pool:
        replies = list(
            pool.map(lambda _: api["apply_glossary_support"]("rail", 3, initial["proposal_id"]), range(2))
        )
    assert {r["already_applied"] for r in replies} == {True, False}
    with pytest.raises(ValueError, match="revision changed"):
        api["apply_glossary_support"]("rail", 3, alternate["proposal_id"])
    assert commit(domains, "rail", 4, [c])["applied_revision"] == 4
    assert api["lookup_domain_glossary"]("finance", 3, "SDK")["rows"][0]["supporting_passages"] == []
    assert commit(domains, "finance", 3, [neighbor])["applied_revision"] == 4
    for d, base in [("rail", c), ("finance", neighbor)]:
        cite = api["lookup_domain_glossary"](d, 4, "SDK")["rows"][0]["supporting_passages"][0]
        assert cite["reviewed_revision"] == 4
        doc = api["read_domain_document"](**cite["read_domain_document"])
        assert [(p["locator"], p["text"]) for p in doc["passages"]] == [
            (base["witnesses"][0]["locator"], base["witnesses"][0]["quote"])
        ]
    remove = {k: c[k] for k in ("term_id", "claim_id", "definition_sha256")}
    commit(domains, "rail", 4, [{**remove, "operation": "remove"}])
    assert api["lookup_domain_glossary"]("rail", 5, "SDK")["rows"][0]["supporting_passages"] == []
    assert len(api["lookup_domain_glossary"]("finance", 4, "SDK")["rows"][0]["supporting_passages"]) == 1


def test_focus_and_historical_document_or_definition(domains):
    api = domain_tools(domains)
    c = claim(domains)
    w = c["witnesses"][0]
    for mutate, message in [
        ({"locator": "none"}, "locator_missing"),
        ({"quote": "missing"}, "quotation_mismatch"),
    ]:
        with pytest.raises(ValueError, match=message):
            api["preview_glossary_support"](
                "rail", 3, [c, {**c, "claim_id": "invalid", "witnesses": [{**w, **mutate}]}]
            )
    with domains._transaction() as conn:
        assert not glossary_support_rows(conn, "rail")
    commit(domains, "rail", 3, [c])
    domains.semantic._save_web_pages("rail", 4, [capture(["New guide."])])
    row = api["lookup_domain_glossary"]("rail", 5, "SDK")["rows"][0]
    assert not row["supporting_passages"] and row["review_issues"][0]["reason"] == "historical_verified"
    old = api["lookup_domain_glossary"]("rail", 5, "SDK", include_historical=True)["rows"][0]
    assert old["supporting_passages"][0]["version_status"] == "historical_verified"
    with domains._transaction(write=True) as conn:
        conn.execute(
            "UPDATE items SET description='Unreviewed sense' WHERE domain_id='rail' AND kind='glossary' AND id='sdk'"
        )
    old = api["lookup_domain_glossary"]("rail", 5, "SDK", include_historical=True)["rows"][0]
    assert not old["supporting_passages"] and old["review_issues"][0]["reason"] == "definition_changed"


def test_duplicate_locator_blocks_primary_and_secondary(domains):
    api = domain_tools(domains)
    c = claim(domains)
    commit(domains, "rail", 3, [c])
    with domains._transaction(write=True) as conn:
        row = conn.execute("SELECT passages FROM domain_documents WHERE domain_id='rail'").fetchone()
        pars = json.loads(row[0])
        pars[5]["locator"] = "p5"
        conn.execute("UPDATE domain_documents SET passages=? WHERE domain_id='rail'", (json.dumps(pars),))
    result = api["lookup_domain_glossary"]("rail", 4, "SDK")["rows"][0]
    assert result["definition_status"] == "locator_missing_or_ambiguous"
    assert result["review_issues"][0]["reason"] == "locator_missing_or_ambiguous"


@pytest.mark.parametrize("legacy", [True, False])
def test_google_roundtrip_and_rejects_forged_quote(domains, tmp_path, monkeypatch, legacy):
    from knowledge_catalog import domain_google_completion
    from knowledge_catalog.gcp import CatalogError

    if legacy:
        monkeypatch.setattr(domain_google_completion, "planned", lambda *args: False)
    monkeypatch.setattr(domain_create, "can_create", lambda *a: True)
    c = claim(domains)
    commit(domains, "rail", 3, [c])
    domains.domain_action("rail", "review", 4)
    domains.domain_action("rail", "publish", 5)
    assert domains.published_domain("rail")["glossary_support"][0]["term_id"] == "sdk"
    cloud = Cloud()
    kwargs = {"session": cloud, "owner_name": "Fixture reviewer"}
    plan = import_google(domains, "rail", PROJECT, REGION, **kwargs)
    receipt = import_google(domains, "rail", PROJECT, REGION, confirmation=plan["confirmation"], **kwargs)
    recovered = DomainStore(tmp_path / "recovered.sqlite3")
    restore_google(recovered, receipt, session=cloud)
    row = domain_tools(recovered)["lookup_domain_glossary"]("rail", 6, "SDK")["rows"][0][
        "supporting_passages"
    ][0]
    assert row["quote"] == c["witnesses"][0]["quote"]
    table = "glossary_support_v1"
    dataset = receipt["resource"].rsplit("/", 1)[-1]
    rows = cloud.tables[dataset, table][1]
    rows[0]["witnesses"][0]["quote"] = "This is absent from the source."
    receipt["row_sha256"][table] = rows_digest(wire_row(GLOSSARY_SUPPORT_SCHEMA, r) for r in rows)
    fresh = DomainStore(tmp_path / "tampered.sqlite3")
    with pytest.raises((ValueError, CatalogError), match="quotation_mismatch" if legacy else "completion marker"):
        restore_google(fresh, receipt, session=cloud)
    assert fresh.list_domains()["domains"] == []
