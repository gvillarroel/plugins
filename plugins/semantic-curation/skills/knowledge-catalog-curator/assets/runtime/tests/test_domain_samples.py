import pytest

from knowledge_catalog.domain_samples import AFTER_SALES, CUSTOMERS, linked_workspace
from knowledge_catalog.domains import DomainStore


def test_linked_examples_preserve_edits_and_scope(tmp_path):
    store = DomainStore(tmp_path / "domains.sqlite3")
    store.request_domain("otro", "Otro")
    linked_workspace(store)
    parent = store.open_domain(CUSTOMERS)
    child = store.open_domain(AFTER_SALES)
    assert child["domain"]["parent_id"] == CUSTOMERS
    assert child["domain"]["parent_origin"] == "editorial"
    for snapshot in (parent, child):
        domain = snapshot["domain"]
        assert domain["example"] and not domain["binding"]
        assert len(domain["counts"]) == 7 and all(domain["counts"].values())
        assert all(row["domain_id"] == domain["id"] for row in snapshot["items"])
    assert next(x for x in parent["items"] if x["id"] == "activo")["description"] != next(
        x for x in child["items"] if x["id"] == "activo"
    )["description"]
    edited = store.domain_action(AFTER_SALES, "update", 1, {"description": "Mi edición"})
    linked_workspace(store)
    assert store.open_domain(AFTER_SALES) == edited
    assert store.open_domain("otro")["items"] == []


def test_linked_examples_conflicting_name_leaves_catalog_untouched(tmp_path):
    store = DomainStore(tmp_path / "domains.sqlite3")
    store.request_domain(AFTER_SALES, "Dominio del usuario")
    before = store.list_domains()
    with pytest.raises(ValueError, match="already in use"):
        linked_workspace(store)
    assert store.list_domains() == before
