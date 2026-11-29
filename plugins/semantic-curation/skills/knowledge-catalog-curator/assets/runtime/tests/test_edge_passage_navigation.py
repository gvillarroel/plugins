import json

import pytest
import test_predicate_notes as lending
from test_domain_ontology import document

from knowledge_catalog import domain_ontology_tools
from knowledge_catalog.domain_ontology_tools import ontology_tools
from knowledge_catalog.domain_semantics import pin_document_quote
from knowledge_catalog.domains import DomainStore


def test_reopen_witnesses_and_nested_contrasts_at_historical_document_revision(tmp_path):
    store = DomainStore(tmp_path / "circulation.db")
    model, notes, base = lending.seed(store, "library")
    revision = lending.apply(store, "library", base, {**model, "predicate_registry": notes})
    store.semantic._save_web_pages("library", revision, [document(lending.SOURCE, "Replacement text.")])
    expected_domain_revision = revision + 1
    read = ontology_tools(store)[-1]
    for view, part, quote in (
        ("relation_evidence", None, lending.PASSAGES[0]),
        ("relation_meaning", None, lending.PASSAGES[0]),
        ("relation_meaning", "assertion_readings", lending.PASSAGES[0]),
        ("relation_meaning", "counterexamples", lending.PASSAGES[2]),
    ):
        page = read("library", lending.TOPIC, view=view, revision=revision, part=part, **lending.LOAN)
        assert page["relation"] == lending.LOAN
        assert page["analysis_revision"] == revision and page["domain_revision"] == expected_domain_revision
        row = page["rows"][0]
        witness = row["witness"] if part else row
        assert witness["passage_status"] == "historical_verified"
        args = witness["read_domain_document"]
        assert args["expected_revision"] == expected_domain_revision and args["sha256"] == witness["sha256"]
        found = store.semantic.read_domain_document(**args)
        assert found["passages"] == [{"locator": witness["locator"], "text": quote, "offset": args["offset"]}]
        assert found["domain_revision"] == expected_domain_revision
        with pytest.raises(ValueError, match="revision changed"):
            store.semantic.read_domain_document(**{**args, "expected_revision": revision})


def test_unicode_coordinates_ambiguity_and_owned_document_versions(tmp_path):
    store = DomainStore(tmp_path / "collection.db")
    for domain in ("conservation", "embroidery"):
        store.request_domain(domain, domain)
    quote = "🧭 Deposit inspected."
    texts = ["🗺 Section", "🪡 " + quote, "OCR ababa, repeated/ repeated/"]
    doc = document("manual", "\n\n".join(texts))
    doc["passages"] = [{"locator": f"p{i}", "text": t} for i, t in enumerate(texts)]
    store.semantic._save_web_pages("conservation", 1, [doc])
    store.semantic._save_web_pages("embroidery", 1, [document("manual", "Different evidence.")])
    sample = dict(domain_id="conservation", source_id="manual", sha256=doc["sha256"], locator="p1", quote=quote)
    cache = {}
    with store._transaction() as conn:
        _, entry = pin_document_quote(conn, "conservation", sample, cache, require_unique=True)
        for phrase in ("aba", "repeated/"):
            assert pin_document_quote(conn, "conservation", {**sample, "locator": "p2", "quote": phrase},
                                      cache, require_unique=True) == ("ambiguous_quotation", None)
        for change, reason in (({"quote":"unrecorded"}, "quotation_mismatch"),
                               ({"locator":"p3"}, "locator_missing_or_ambiguous")):
            assert pin_document_quote(conn, "conservation", {**sample, **change}, cache,
                                      require_unique=True) == (reason, None)
        assert pin_document_quote(conn, "embroidery", sample, cache) == ("foreign_domain", None)
        assert pin_document_quote(conn, "embroidery", {**sample, "domain_id":"embroidery"}, cache) == (
            "pinned_version_missing", None)
    args = {**entry["read_domain_document"], "expected_revision":2}
    assert args["offset"] == len(texts[0] + "\n\n🪡 ") and args["limit"] == len(quote)
    assert store.semantic.read_domain_document(**args)["passages"][0]["text"] == quote
    with pytest.raises(ValueError, match="document version"):
        store.semantic.read_domain_document(**{**args, "domain_id":"embroidery"})
    with store._transaction(write=True) as conn:
        rows = [{**p, "text":"Damaged heading" if not i else p["text"]} for i,p in enumerate(doc["passages"])]
        conn.execute("UPDATE domain_documents SET passages=? WHERE domain_id=?", (json.dumps(rows),"conservation"))
    with pytest.raises(ValueError, match="differs from the pinned"):
        store.semantic.read_domain_document(**args)


def test_ambiguous_legacy_source_keeps_the_reference_without_an_exact_link(tmp_path, monkeypatch):
    monkeypatch.setattr(lending, "PASSAGES", ["Common clause.", "Common clause. More detail.", "Other scope."])
    store = DomainStore(tmp_path / "ambiguous.db")
    _, _, revision = lending.seed(store, "library")
    read = ontology_tools(store)[-1]
    row = read("library", lending.TOPIC, view="relation_evidence", revision=revision, **lending.LOAN)["rows"][0]
    assert row["passage_status"] == "ambiguous_quotation" and "read_domain_document" not in row
    assert row["source_id"] == lending.SOURCE and row["locator"] == "p1"
    local = read("library", lending.TOPIC, view="source", revision=revision, source_id=lending.SOURCE, part="relations")
    assert local["rows"][0]["passage_status"] == "ambiguous_quotation"
    assert "read_domain_document" not in local["rows"][0]


def test_source_concepts_and_arrows_open_their_own_historical_record_even_when_urls_collide(tmp_path):
    store = DomainStore(tmp_path / "versions.db")
    _, _, revision = lending.seed(store, "library")
    original = document(lending.SOURCE, " ".join(lending.PASSAGES))
    mirror = document("lending-mirror", original["text"])
    store.semantic._save_web_pages("library", revision, [mirror, document(lending.SOURCE, "Updated policy.")])
    # Imported aliases may refer to the same URL and digest under a different source ID.
    with store._transaction(write=True) as conn:
        conn.execute("UPDATE domain_documents SET url=? WHERE domain_id=? AND source_id=?",
                     (original["url"], "library", mirror["id"]))
    read = ontology_tools(store)[-1]
    for part in ("concepts", "relations"):
        page = read("library", lending.TOPIC, view="source", source_id=lending.SOURCE, revision=revision,
                    part=part, offset=1, limit=1)
        row, = page["rows"]
        assert row["topic_id"] == lending.TOPIC and row["analysis_revision"] == revision
        assert row["passage_status"] == "historical_verified" and page["next_offset"] == 2
        request = row["read_domain_document"]
        assert request["source_id"] == original["id"] and request["sha256"] == original["sha256"]
        result = store.semantic.read_domain_document(**request)
        assert result["passages"] == [{"text": row["quote"], "offset": request["offset"], "locator": row["locator"]}]
        with pytest.raises(ValueError, match="revision changed"):
            store.semantic.read_domain_document(**{**request, "expected_revision": revision})


@pytest.mark.parametrize("marker", [
    {"domain_id": "another"}, {"topic_id": "another"}, {"analysis_revision": 777},
    {"source_id": "other-record"}, {"sha256": "1" * 64},
])
def test_source_quote_refuses_a_mismatched_stored_owner(tmp_path, monkeypatch, marker):
    store = DomainStore(tmp_path / "ownership.db")
    _, _, revision = lending.seed(store, "library")
    read_core = domain_ontology_tools.core.read_domain_ontology

    def legacy(*args, **kwargs):
        result = read_core(*args, **kwargs)
        result["source"]["concepts"][0].update(marker, read_domain_document={"offset":0})
        return result

    monkeypatch.setattr(domain_ontology_tools.core, "read_domain_ontology", legacy)
    with pytest.raises(ValueError, match="another source"):
        ontology_tools(store)[-1]("library", lending.TOPIC, view="source", revision=revision, source_id=lending.SOURCE)


@pytest.mark.parametrize(("marker", "reason"), [({"domain_id": "university"}, "foreign_domain"),
                                                ({"topic_id": "acquisition"}, "foreign_topic")])
def test_explicit_legacy_owner_never_receives_a_source_pin(tmp_path, monkeypatch, marker, reason):
    store = DomainStore(tmp_path / "legacy.db")
    _, _, revision = lending.seed(store, "library")
    original = domain_ontology_tools._cited_edges

    def old_rows(bundle, page):
        return [{**row, **marker, "read_domain_document": {"offset": 0}} for row in original(bundle, page)]

    monkeypatch.setattr(domain_ontology_tools, "_cited_edges", old_rows)
    row = ontology_tools(store)[-1]("library", lending.TOPIC, view="relation_evidence",
                                    revision=revision, **lending.LOAN)["rows"][0]
    assert row["passage_status"] == reason and "read_domain_document" not in row
