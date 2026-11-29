import hashlib
import json

import pytest
from pydantic import ValidationError

from knowledge_catalog.domain_glossary_lookup import _pair_citation
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore


def capture(passages):
    text = "\n\n".join(passages)
    return dict(
        id="guide",
        url="https://example.org/guide",
        title="Guide",
        language="en",
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        fetched_at="2026-11-27T00:00:00Z",
        passages=[{"locator": f"p{i}", "text": v} for i, v in enumerate(passages, 1)],
    )


@pytest.fixture
def domains(tmp_path):
    store = DomainStore(tmp_path / "private.sqlite3")
    records = {
        "rail": [
            ("freight", "Rail freight (RF)", "Freight moves by train."),
            ("fare", "Rail fare (RF)", "A price for a rail trip."),
            ("leaf", "Leaf (botany)", "A plant structure."),
            ("abc", "Another meaning (ABC)", "A qualified heading."),
            ("sdk", "Software development kit (SDK)", "Tools for building a program."),
        ],
        "finance": [
            ("freight", "Risk factor (RF)", "A variable associated with possible loss."),
            ("sdk", "Software development kit (SDK)", "A finance integration kit."),
        ],
    }
    for domain, terms in records.items():
        store.request_domain(domain, domain)
        body = [text for _, _, text in terms]
        body.extend(
            ["Rail freight (RF) moves goods.", "ＲＦ (Rail fare) can be quoted in euros."]
            if domain == "rail"
            else [
                "Risk factor (RF) changes a risk estimate.",
                "Software development kit (SDK) is the registered expansion.",
            ]
        )
        store.semantic._save_web_pages(domain, 1, [capture(body)])
        changes = [
            dict(
                kind="glossary",
                id=key,
                title=title,
                description=description,
                source_id="guide",
                locator=f"p{i}",
                quote=description,
            )
            for i, (key, title, description) in enumerate(terms, 1)
        ]
        pre = store.semantic.preview_semantic_changes(domain, 2, changes)
        store.semantic.apply_semantic_changes(domain, 2, pre["proposal_id"])
    return store


def test_registered_forms_and_senses_are_paged_inside_one_domain(domains):
    read = domain_tools(domains)["lookup_domain_glossary"]
    one = read("rail", 3, "  ＲＦ ", limit=1)
    assert (one["resolution"], one["total"], one["verified_total"], one["next_offset"]) == (
        "ambiguous",
        2,
        2,
        1,
    )
    two = read("rail", 3, "RF", offset=1, limit=1)
    assert (two["resolution"], two["next_offset"]) == ("ambiguous", None)
    assert [r["id"] for r in one["rows"] + two["rows"]] == ["fare", "freight"]
    for row in one["rows"] + two["rows"]:
        assert row["domain_id"] == "rail" and row["matched_form"] == "initialism"
        assert row["alias"]["basis"] == "cited_pair" and row["alias"]["citation"]["locator"] in ("p6", "p7")
        assert row["definition_citation"]["locator"] in ("p1", "p2")
    assert read("rail", 3, "rail   freight")["rows"][0]["matched_form"] == "expansion"
    assert read("rail", 3, "Rail freight (RF)")["rows"][0]["matched_form"] == "preferred"
    empty = read("rail", 3, "RF", offset=2, limit=1)
    assert empty["resolution"] == "ambiguous" and empty["rows"] == []
    other = read("finance", 3, "RF")
    assert (
        other["resolution"] == "unique"
        and other["rows"][0]["definition"] == "A variable associated with possible loss."
    )
    assert read("finance", 3, "Rail fare")["resolution"] == "unmatched"


def test_query_keeps_meaningful_symbols_and_accepts_unicode_equivalents(domains):
    read = domain_tools(domains)["lookup_domain_glossary"]
    terms = {"c": "C", "c-plus": "C++", "c-sharp": "C#", "dotnet": ".NET", "cafe": "Café"}
    document = capture(["A reference term for this test."])
    document.update(id="symbols", url="https://example.org/symbols")
    domains.semantic._save_web_pages("rail", 3, [document])
    draft = [
        dict(
            kind="glossary",
            id=key,
            title=title,
            description=title,
            source_id="symbols",
            quote="A reference term",
            locator="p1",
        )
        for key, title in terms.items()
    ]
    proposal = domains.semantic.preview_semantic_changes("rail", 4, draft)
    domains.semantic.apply_semantic_changes("rail", 4, proposal["proposal_id"])
    for key, spelling in [
        ("c", "C"),
        ("c-plus", "Ｃ＋＋"),
        ("c-sharp", "c#"),
        ("dotnet", "．ＮＥＴ"),
        ("cafe", "Cafe\u0301"),
    ]:
        result = read("rail", 5, spelling)
        assert result["resolution"] == "unique" and result["rows"][0]["id"] == key
    for spelling in ("C+", "NET", "R.F.", "RF?", "RFC"):
        assert read("rail", 5, spelling)["total"] == 0
    with pytest.raises(ValueError, match="glossary query"):
        read("rail", 5, "RF\x00")


def test_pair_attestation_uses_same_case_folding_and_returns_exact_original_text():
    ref = {
        "source_id": "guide",
        "sha256": "a" * 64,
        "url": "https://example.org/guide",
        "source_is_current": True,
        "locator": "pair",
    }
    pair = ("Risk factor", "RF")
    # Default re.IGNORECASE treats dotless i as I; the registered spellings do not.
    doc = {"passages": {"pair": "Rısk factor (RF)."}}
    assert _pair_citation(pair, ref, doc) is None
    doc["passages"]["pair"] = "Programme: ＲＦ （Risk factor） is its label."
    assert _pair_citation(pair, ref, doc)["quote"] == "ＲＦ （Risk factor）"
    doc["passages"]["pair"] = "The ﬃ ligature can shift offsets. Risk factor (RF)."
    proof = _pair_citation(pair, ref, doc)
    assert proof["quote"] in doc["passages"]["pair"] and "Risk factor (RF)" in proof["quote"]


def test_alias_provenance_qualified_terms_and_integrity(domains):
    read = domain_tools(domains)["lookup_domain_glossary"]
    sdk = read("rail", 3, "SDK")["rows"][0]
    assert sdk["alias"]["basis"] == "editorial_label" and sdk["alias"]["citation"] is None
    assert sdk["definition_status"] == "verbatim"
    assert read("finance", 3, "SDK")["rows"][0]["alias"]["basis"] == "cited_pair"
    assert read("rail", 3, "Leaf (botany)")["total"] == 1
    assert read("rail", 3, "Leaf")["total"] == 0 and read("rail", 3, "ABC")["total"] == 0
    with domains._transaction(write=True) as conn:
        conn.execute(
            "UPDATE semantic_evidence SET quote='Different quote' WHERE domain_id='rail' AND id='fare'"
        )
    found = read("rail", 3, "RF")
    assert found["resolution"] == "unique" and found["verified_total"] == 1 and found["total"] == 2
    assert (
        found["rows"][1]["definition_status"] == "quotation_mismatch"
        and found["rows"][1]["alias"]["citation"] is None
    )
    with domains._transaction(write=True) as conn:
        conn.execute(
            "UPDATE domain_documents SET passages=? WHERE domain_id='rail'",
            (json.dumps([{"locator": "p1", "text": "Freight moves by train."}]),),
        )
    bad = read("rail", 3, "RF")
    assert bad["resolution"] == "unmatched" and bad["citation_status_counts"] == {
        "document_digest_mismatch": 2
    }
    assert read("finance", 3, "RF")["resolution"] == "unique"


def test_read_revision_older_pin_manual_record_and_input_contract(domains):
    read = domain_tools(domains)["lookup_domain_glossary"]
    domains.semantic._save_web_pages("rail", 3, [capture(["This source changed."])])
    with pytest.raises(ValueError, match="revision"):
        read("rail", 3, "RF", offset=1)
    row = read("rail", 4, "Rail freight")["rows"][0]
    assert row["definition_status"] == "verbatim" and row["definition_citation"]["source_is_current"] is False
    assert row["alias"]["citation"]["source_is_current"] is False
    domains.domain_action(
        "rail",
        "add",
        4,
        {"kind": "glossary", "id": "manual", "title": "Manual label", "description": "Editorial entry."},
    )
    manual = read("rail", 5, "Manual label")
    assert (manual["total"], manual["verified_total"], manual["resolution"]) == (1, 0, "unmatched")
    assert manual["rows"][0]["definition_status"] == "uncited"
    for args in (
        ("rail", 5, ""),
        ("rail", 5, "  "),
        ("rail", 5, "x" * 513),
        ("rail", 5, "RF", -1),
        ("rail", 5, "RF", 0, 41),
        ("missing", 5, "RF"),
    ):
        with pytest.raises(ValueError):
            read(*args)
    for args in (("rail", True, "RF"), ("rail", 5, "RF", False), ("rail", 5, "RF", 0, "2")):
        with pytest.raises(ValidationError):
            read(*args)


def test_definition_and_alias_have_separate_pinned_targets_for_each_sense(domains):
    api=domain_tools(domains)
    for owner,term_id in [("rail","fare"),("rail","freight"),("finance","freight")]:
        result=api["lookup_domain_glossary"](owner,3,"RF")
        row=next(r for r in result["rows"] if r["id"]==term_id)
        for kind,citation in [("definition",row["definition_citation"]),("alias",row["alias"]["citation"])]:
            assert (citation["domain_id"],citation["domain_revision"],citation["term_id"],citation["citation_kind"])==(owner,3,term_id,kind)
            target=citation["read_domain_document"]
            assert target["expected_revision"]==3 and target["sha256"]==citation["sha256"]
            page=api["read_domain_document"](**target)
            assert page["domain_id"]==owner and page["domain_revision"]==3
            assert page["passages"]==[dict(locator=citation["locator"],offset=target["offset"],text=citation["quote"])]
            other="finance" if owner=="rail" else "rail"
            with pytest.raises(ValueError,match="document version"):
                api["read_domain_document"](**{**target,"domain_id":other})
        assert row["definition_citation"]["read_domain_document"]["offset"] != row["alias"]["citation"]["read_domain_document"]["offset"]


def test_historical_definition_and_alias_reopen_the_original_version(domains):
    api=domain_tools(domains)
    previous=api["lookup_domain_glossary"]("rail",3,"Rail freight")["rows"][0]
    domains.semantic._save_web_pages("rail",3,[capture(["A different account of freight."])])
    row=api["lookup_domain_glossary"]("rail",4,"Rail freight")["rows"][0]
    for old,citation in [(previous["definition_citation"],row["definition_citation"]),(previous["alias"]["citation"],row["alias"]["citation"])]:
        assert citation["passage_status"]=="historical_verified" and citation["source_is_current"] is False
        with pytest.raises(ValueError,match="revision"):
            api["read_domain_document"](**old["read_domain_document"])
        page=api["read_domain_document"](**citation["read_domain_document"])
        assert page["domain_revision"]==4 and page["document"]["sha256"]==old["sha256"]
        assert page["passages"][0]["text"]==old["quote"]


def test_duplicate_or_ambiguous_evidence_withholds_direct_navigation(tmp_path):
    store=DomainStore(tmp_path/"catalog.sqlite3")
    store.request_domain("rail","Rail")
    doc=capture(["RF means freight. RF means freight.","Rail freight (RF) or Rail freight (RF)."])
    store.semantic._save_web_pages("rail",1,[doc])
    changes=[dict(kind="glossary",id="freight",title="Rail freight (RF)",description="Rail shipment.",source_id="guide",locator="p1",quote="RF means freight.")]
    pre=store.semantic.preview_semantic_changes("rail",2,changes)
    store.semantic.apply_semantic_changes("rail",2,pre["proposal_id"])
    read=domain_tools(store)["lookup_domain_glossary"]
    row=read("rail",3,"RF")["rows"][0]
    assert row["definition_status"]=="verbatim" and row["alias"]["basis"]=="cited_pair"
    for citation in [row["definition_citation"],row["alias"]["citation"]]:
        assert citation["passage_status"]=="ambiguous_quotation" and "read_domain_document" not in citation
    api=domain_tools(store)
    support=dict(term_id="freight",claim_id="usage",question="Which guide uses the abbreviation?",definition_sha256=row["definition_sha256"],
                 witnesses=[dict(domain_id="rail",source_id="guide",sha256=doc["sha256"],locator="p2",quote="Rail freight (RF)")])
    preview=api["preview_glossary_support"]("rail",3,[support])
    api["apply_glossary_support"]("rail",3,preview["proposal_id"])
    duplicate=read("rail",4,"RF")["rows"][0]
    assert duplicate["supporting_passages"]==[] and duplicate["review_issues"][0]["reason"]=="ambiguous_quotation"
    doc["passages"][1]["locator"]="p1"
    with store._transaction(write=True) as conn:
        conn.execute("UPDATE domain_documents SET passages=? WHERE domain_id='rail'",(json.dumps(doc["passages"]),))
    row=read("rail",4,"RF")["rows"][0]
    assert row["definition_status"]=="locator_missing_or_ambiguous"
    assert "read_domain_document" not in row["definition_citation"] and row["alias"]["citation"] is None


def test_alias_and_cross_page_quote_use_original_unicode_indices(tmp_path):
    store=DomainStore(tmp_path/"catalog.sqlite3")
    store.request_domain("rail","Rail")
    quote="Rail 🚃 freight."
    text="🚉"*2994+quote
    pair="ＲＦ （Rail freight）"
    alias_text="𐐀 ﬃ e\u0301 ß. "+pair
    doc=capture([text,alias_text])
    store.semantic._save_web_pages("rail",1,[doc])
    pre=store.semantic.preview_semantic_changes("rail",2,[dict(kind="glossary",id="freight",title="Rail freight (RF)",description=quote,source_id="guide",locator="p1",quote=quote)])
    store.semantic.apply_semantic_changes("rail",2,pre["proposal_id"])
    api=domain_tools(store)
    row=api["lookup_domain_glossary"]("rail",3,"RF")["rows"][0]
    for c,start,expected in [(row["definition_citation"],2994,quote),(row["alias"]["citation"],len(text)+2+alias_text.index(pair),pair)]:
        target=c["read_domain_document"]
        assert (target["offset"],target["limit"],c["quote"])==(start,len(expected),expected)
        assert api["read_domain_document"](**target)["passages"][0]["text"]==expected
