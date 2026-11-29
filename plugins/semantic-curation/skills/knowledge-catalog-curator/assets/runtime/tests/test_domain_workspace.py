import base64
import io
import json
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import pytest

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_cli import example_workspace
from knowledge_catalog.domains import DomainStore

BINDING = "projects/test-project/locations/us/dataDomains/ventas"


@pytest.fixture
def store(tmp_path):
    return DomainStore(tmp_path / "domains.sqlite3")


def change(store, owner, action, payload=None):
    revision = store.open_domain(owner)["domain"]["revision"]
    return store.domain_action(owner, action, revision, payload)


def test_legacy_history_translates_only_recognized_system_notes(store):
    note = "2 fichas · 0123456789ab"
    store.request_domain("example", "Sample")
    with store._transaction(write=True) as conn:
        conn.executemany(
            "INSERT INTO history VALUES ('example',?,?,'2026-01-01',?)",
            [(2,"semantic",note), (3,"review",note)],
        )
    review, semantic, _ = store.open_domain("example")["history"]
    assert review["note"] == note and "original_note" not in review
    assert semantic["note"] == "2 records · 0123456789ab" and semantic["original_note"] == note
    with store._transaction() as conn:
        assert conn.execute("SELECT note FROM history WHERE revision=2").fetchone()[0] == note


def test_scoped_lookups_edits_relations_and_exports(store):
    assert store.list_domains() == {"domains": []}
    example_workspace(store)
    with pytest.raises(ValueError):
        example_workspace(store)
    for owner, term in (("ventas", "invoiced"), ("soporte", "open")):
        matches = store.explore_knowledge(owner, "Active customer")["items"]
        assert len(matches) == 1 and matches[0]["domain_id"] == owner and term in matches[0]["description"]
    with pytest.raises(ValueError, match="same domain"):
        change(store, "ventas", "edit", {"kind": "source", "id": "clientes", "operator_id": "automatizacion"})
    with pytest.raises(ValueError, match="Reassign"):
        change(store, "ventas", "remove", {"kind": "operator", "id": "mesa"})
    for owner in ("ventas", "soporte"):
        change(store, owner, "review", {"note": "Revisión del ejemplo"})
        change(store, owner, "publish")
    assert store.build_domain_plugin("ventas") == store.build_domain_plugin("ventas")
    change(store, "ventas", "remove", {"kind": "source", "id": "clientes"})
    assert store.open_domain("ventas")["domain"]["status"] == "draft"
    with pytest.raises(ValueError, match="Review"):
        change(store, "ventas", "publish")
    assert store.open_domain("soporte")["domain"]["counts"]["source"] == 2
    archive = store.build_domain_plugin("ventas")
    with ZipFile(io.BytesIO(base64.b64decode(archive["content_base64"]))) as bundle:
        release = json.loads(bundle.read("skills/ventas/resources/domain.json"))
        assert release == store.published_domain("ventas")
        assert release["domain"]["revision"] == 3
        assert {r["domain_id"] for r in release["items"]} == {"ventas"}
        assert "soporte" not in json.dumps(release)
        assert any(r["id"] == "clientes" for r in release["items"])
        assert json.loads(bundle.read(".codex-plugin/plugin.json"))["version"] == "1.0.3"
        assert ".claude-plugin/plugin.json" in bundle.namelist()


def test_stale_or_concurrent_edit_cannot_retarget_or_overwrite(store):
    store.request_domain("ventas", "Ventas")
    store.request_domain("soporte", "Soporte")

    def apply(title):
        try:
            return store.domain_action("ventas", "add", 1, {"kind": "source", "id": "same", "title": title})
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sum(bool(r) for r in workers.map(apply, ["Uno", "Dos"])) == 1
    assert store.open_domain("ventas")["domain"]["revision"] == 2
    assert store.open_domain("soporte")["items"] == []
    with pytest.raises(ValueError):
        change(
            store, "ventas", "edit", {"domain_id": "soporte", "kind": "source", "id": "same", "title": "x"}
        )
    with pytest.raises(ValueError):
        store.open_domain("../ventas")
    with pytest.raises(ValueError):
        store.domain_action("soporte", "review", True)
    assert store.open_domain("soporte")["domain"]["revision"] == 1


def test_atomic_google_capture_isolated_from_manual_and_other_domain(store, monkeypatch):
    monkeypatch.setattr(domain_provider, "domain_context", lambda binding: {"uid": binding.split("/")[-1]})
    records = [{"id": "gcp-first", "kind": "source", "title": "Clientes", "reference": "entry-01"}]
    monkeypatch.setattr(domain_provider, "discover", lambda binding: records.copy())
    store.request_domain("ventas", "Ventas", binding=BINDING)
    store.request_domain("soporte", "Soporte", binding=BINDING.replace("ventas", "soporte"))
    change(store, "ventas", "add", {"kind": "source", "id": "manual", "title": "Clientes"})
    change(store, "ventas", "sync")
    change(store, "soporte", "sync")
    previous = store.open_domain("ventas")
    assert {r["origin"] for r in previous["items"]} == {"manual", "google"}
    with pytest.raises(ValueError):
        change(store, "ventas", "edit", {"kind": "source", "id": "gcp-first", "title": "Rename"})
    records.append(records[0])
    with pytest.raises(ValueError):
        change(store, "ventas", "sync")
    assert store.open_domain("ventas") == previous
    records.clear()
    change(store, "ventas", "sync")
    assert [r["id"] for r in store.open_domain("ventas")["items"]] == ["manual"]
    assert [r["id"] for r in store.open_domain("soporte")["items"]] == ["gcp-first"]


def test_google_aliases_and_recreation_are_detected(store, monkeypatch):
    uid = {"value": "google-uid-1"}
    monkeypatch.setattr(domain_provider, "domain_context", lambda binding: {"uid": uid["value"]})
    store.request_domain("ventas", "Ventas", binding=BINDING)
    alias = BINDING.replace("test-project", "123456789")
    assert store.list_domains()["domains"][0]["google_uid"] == "google-uid-1"
    with pytest.raises(ValueError):
        store.request_domain("alias", "Otro nombre", binding=alias)
    store.request_domain("otra", "Solicitud")
    with pytest.raises(ValueError):
        change(store, "otra", "update", {"binding": alias})
    assert store.open_domain("otra")["domain"]["binding"] == ""
    assert store.open_domain("otra")["domain"]["google_uid"] == ""
    with pytest.raises(ValueError):
        change(store, "ventas", "update", {"binding": ""})
    uid["value"] = "google-uid-2"
    store.request_domain("soporte", "Ventas", binding=BINDING.replace("ventas", "soporte"))
    headers = {row["id"]: row for row in store.list_domains()["domains"]}
    assert headers["ventas"]["title"] == headers["soporte"]["title"]
    assert headers["ventas"]["google_uid"] != headers["soporte"]["google_uid"]
    with pytest.raises(ValueError, match="identity"):
        store.domain_context("ventas")
    with pytest.raises(ValueError, match="identity"):
        change(store, "ventas", "sync")


def test_a_verified_parent_is_a_directory_link_without_inherited_items(store, monkeypatch):
    def identity(binding):
        name = binding.rsplit("/", 1)[-1]
        canonical = binding.replace("test-project", "123456789")
        return {
            "uid": name,
            "canonical_binding": canonical,
            "parent": canonical.replace("division", "ventas") if name == "division" else "",
        }

    monkeypatch.setattr(domain_provider, "domain_context", identity)
    store.request_domain("hijo", "División", binding=BINDING.replace("ventas", "division"))
    assert store.open_domain("hijo")["domain"]["parent_id"] is None
    store.request_domain("matriz", "Empresa", binding=BINDING)
    change(store, "matriz", "add", {"kind": "source", "id": "interna", "title": "Fuente de matriz"})
    child = store.open_domain("hijo")
    assert child["domain"]["parent_id"] == "matriz" and child["items"] == []


def test_concurrent_sync_preserves_the_intervening_edit(store, monkeypatch):
    monkeypatch.setattr(domain_provider, "domain_context", lambda binding: {"uid": "uid-1"})
    store.request_domain("ventas", "Ventas", binding=BINDING)

    def remote_read(binding):
        change(store, "ventas", "update", {"description": "Nueva descripción"})
        return []

    monkeypatch.setattr(domain_provider, "discover", remote_read)
    with pytest.raises(ValueError, match="revision"):
        change(store, "ventas", "sync")
    result = store.open_domain("ventas")
    assert result["domain"]["description"] == "Nueva descripción"
    assert [row["action"] for row in result["history"]] == ["update", "request"]


def test_skill_handoff_and_context_accept_only_imports_in_selected_domain(store, monkeypatch):
    monkeypatch.setattr(
        domain_provider, "domain_context", lambda binding: {"uid": binding.rsplit("/", 1)[-1]}
    )
    store.request_domain("ventas", "Ventas", binding=BINDING)
    store.request_domain("soporte", "Soporte", binding=BINDING.replace("ventas", "soporte"))
    monkeypatch.setattr(
        domain_provider,
        "discover",
        lambda binding: [{"id": "gcp-owned", "kind": "source", "title": "Origen", "reference": "owned-here"}],
    )
    change(store, "ventas", "sync")
    monkeypatch.setattr(
        domain_provider,
        "skill_handoff",
        lambda binding, capability_id, references: {"refs": references, "binding": binding},
    )
    handoff = store.prepare_catalog_skill("ventas", "discover-assets", ["gcp-owned"])["handoff"]
    assert handoff["refs"] == ["owned-here"] and handoff["binding"] == BINDING
    assert handoff["workspace_command"][:4] == ["kc", "domains", "skills", "ventas"]
    assert handoff["workspace_command"][4:6] == ["--expected-revision", str(handoff["domain_revision"])]
    assert handoff["plugin_skill"] == "kc-discover-assets"
    assert handoff["skill_resource"] == "kc://skills/kc-discover-assets/SKILL.md"
    with pytest.raises(ValueError):
        store.prepare_catalog_skill("soporte", "discover-assets", ["gcp-owned"])
    with pytest.raises(ValueError):
        store.domain_context("soporte", "gcp-owned")
