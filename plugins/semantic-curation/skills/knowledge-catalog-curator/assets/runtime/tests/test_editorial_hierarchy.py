import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from knowledge_catalog import domain_provider
from knowledge_catalog.domains import DomainStore


@pytest.fixture
def store(tmp_path):
    return DomainStore(tmp_path / "domains.sqlite3")


def update(store, domain_id, **fields):
    revision = store.open_domain(domain_id)["domain"]["revision"]
    return store.domain_action(domain_id, "update", revision, fields)


def test_existing_workspace_gets_hierarchy_without_changing_its_domains(store):
    previous = store.request_domain("grupo", "Grupo")
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("DROP TABLE editorial_hierarchy")
    migrated = DomainStore(store.path)
    assert migrated.open_domain("grupo") == previous
    assert migrated.request_domain("hijo", "Hijo", parent_id="grupo")["domain"]["parent_id"] == "grupo"


def test_editorial_relation_preserves_ownership_and_release(store):
    store.request_domain("grupo", "Clientes")
    child = store.request_domain("digital", "Clientes", parent_id="grupo")["domain"]
    assert (child["parent_id"], child["parent_origin"], child["parent_binding"]) == ("grupo", "editorial", "")
    assert not child["binding"] and not child["google_uid"]
    store.request_domain("nieto", "Nieta", parent_id="digital")
    own = store.open_domain("grupo")
    assert own["hierarchy"] == {"parent": None, "subdomains": [{"id": "digital", "title": "Clientes"}]}
    assert store.open_domain("digital")["hierarchy"] == {
        "parent": {"id": "grupo", "title": "Clientes"},
        "subdomains": [{"id": "nieto", "title": "Nieta"}],
    }
    for owner in ("grupo", "digital"):
        store.domain_action(owner, "add", 1, {"kind": "source", "id": "clientes", "title": owner})
        assert [i["domain_id"] for i in store.explore_knowledge(owner)["items"]] == [owner]
    assert [i["domain_id"] for i in store.open_domain("grupo")["items"]] == ["grupo"]
    store.domain_action("digital", "review", 2)
    store.domain_action("digital", "publish", 3)
    update(store, "digital", parent_id=None)
    reopened = DomainStore(store.path)
    assert reopened.open_domain("digital")["domain"]["parent_origin"] is None
    release = reopened.published_domain("digital")
    assert release["domain"]["parent_id"] == "grupo"
    assert [i["title"] for i in release["items"]] == ["digital"]
    assert [i["title"] for i in reopened.open_domain("grupo")["items"]] == ["grupo"]


def test_validate_parent_in_same_store_and_reject_cycles_atomically(store, tmp_path):
    DomainStore(tmp_path / "other.sqlite3").request_domain("externo", "Externo")
    with pytest.raises(ValueError, match="does not exist"):
        store.request_domain("hijo", "Hijo", parent_id="externo")
    assert store.list_domains() == {"domains": []}
    with pytest.raises(ValueError, match="cycle"):
        store.request_domain("grupo", "Grupo", parent_id="grupo")
    store.request_domain("grupo", "Grupo")
    store.request_domain("division", "División", parent_id="grupo")
    store.request_domain("equipo", "Equipo", parent_id="division")
    before = store.open_domain("grupo")
    with pytest.raises(ValueError, match="cycle"):
        update(store, "grupo", parent_id="equipo", title="Otro")
    assert store.open_domain("grupo") == before
    moved = update(store, "equipo", parent_id="grupo")
    assert moved["domain"]["parent_id"] == "grupo"
    with pytest.raises(ValueError, match="revision"):
        store.domain_action("equipo", "update", 1, {"parent_id": None})


def test_concurrent_reciprocal_parent_assignments(store):
    store.request_domain("uno", "Uno")
    store.request_domain("dos", "Dos")

    def assign(pair):
        child, parent = pair
        try:
            store.domain_action(child, "update", 1, {"parent_id": parent})
        except ValueError as error:
            assert "cycle" in str(error)
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(assign, [("uno", "dos"), ("dos", "uno")])) == [False, True]
    assert sum(d["parent_origin"] == "editorial" for d in store.list_domains()["domains"]) == 1


def test_google_binding_cannot_mask_or_impersonate_an_editorial_link(store, monkeypatch):
    base = "projects/test-project/locations/us/dataDomains/"
    monkeypatch.setattr(
        domain_provider,
        "domain_context",
        lambda binding: {
            "uid": binding.rsplit("/", 1)[1],
            "parent": base + "grupo" if binding.endswith("hijo") else "",
        },
    )
    store.request_domain("grupo", "Grupo")
    store.request_domain("equipo", "Equipo", parent_id="grupo")
    for owner in ("grupo", "equipo"):
        with pytest.raises(ValueError, match="Remove the domain"):
            update(store, owner, binding=base + owner)
        assert store.open_domain(owner)["domain"]["binding"] == ""
    update(store, "equipo", parent_id=None)
    update(store, "grupo", binding=base + "grupo")
    with pytest.raises(ValueError, match="Choose an editorial parent"):
        update(store, "equipo", parent_id="grupo")
    child = store.request_domain("hijo", "Hijo", binding=base + "hijo")["domain"]
    assert (child["parent_origin"], child["parent_id"], child["parent_binding"]) == (
        "google",
        "grupo",
        base + "grupo",
    )
    with pytest.raises(ValueError, match="Google manages"):
        update(store, "hijo", parent_id=None)
    assert store.open_domain("hijo")["domain"] == child
    assert store.open_domain("grupo")["hierarchy"] == {
        "parent": None,
        "subdomains": [{"id": "hijo", "title": "Hijo"}],
    }
    assert store.open_domain("hijo")["hierarchy"] == {
        "parent": {"id": "grupo", "title": "Grupo"},
        "subdomains": [],
    }
