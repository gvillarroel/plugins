import pytest

from knowledge_catalog.domains import DomainStore


def test_literal_typeahead_and_duplicate_titles_only_expose_headers(tmp_path):
    store = DomainStore(tmp_path / "mentions.db")
    for identifier in ("bank", "bank-west"):
        store.request_domain(identifier, "Créditos", "Private details about the domain.")
    store.request_domain("retail", "Tiendas")
    store.domain_action("retail", "add", 1, {"id": "bank", "kind": "source", "title": "Créditos"})
    expected = [{"id": "bank", "title": "Créditos"}, {"id": "bank-west", "title": "Créditos"}]
    assert store.mention_headers("CRÉDIT") == store.mention_headers("credito") == expected
    assert store.mention_headers("bank") == expected
    assert store.mention_headers("west") == [expected[1]]
    assert store.mention_headers("%") == [] and store.mention_headers("_") == []
    assert store.mention_headers("Private") == []
    assert store.domain_header("bank") == expected[0]
    with pytest.raises(ValueError):
        store.domain_header("bank/bad")


def test_empty_picker_is_bounded_and_exact_match_wins(tmp_path):
    store = DomainStore(tmp_path / "mentions.db")
    for i in range(35):
        store.request_domain(f"item-{i}", f"Alpha {i}")
    store.request_domain("match", "Zulu match")
    store.request_domain("another", "match")
    assert len(store.mention_headers("")) == 30
    assert [row["id"] for row in store.mention_headers("match")] == ["match", "another"]
