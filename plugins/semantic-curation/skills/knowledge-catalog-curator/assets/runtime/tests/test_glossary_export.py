import hashlib
import json
import subprocess
import sys
from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfReader

from test_domain_report import approved_fixture
from knowledge_catalog.domain_report import build_domain_report, export_report, report_snapshot
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.glossary_archive_replay import verify_glossary_archive


def captured(definition, support):
    passages = [{"locator": "p1", "text": definition}, {"locator": "p2", "text": support}]
    text = "\n\n".join(p["text"] for p in passages)
    return {
        "id": "guide", "title": "Field guide", "url": "https://example.org/guide",
        "fetched_at": "2026-11-27T00:00:00Z", "language": "en", "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(), "passages": passages,
    }


@pytest.fixture
def catalog(tmp_path):
    store = DomainStore(tmp_path / "catalog.sqlite3")
    for name, definition, support in [
        ("library", "A reserve is a shelf of requested books.", "The librarian fills a request from this shelf."),
        ("transport", "A reserve is a spare vehicle.", "The dispatcher chooses a replacement vehicle."),
    ]:
        store.request_domain(name, name.title())
        doc = captured(definition, support)
        store.semantic._save_web_pages(name, 1, [doc])
        change = dict(kind="glossary", id="reserve", title="Reserve", description=definition,
                      source_id="guide", locator="p1", quote=definition)
        primary = store.semantic.preview_semantic_changes(name, 2, [change])
        store.semantic.apply_semantic_changes(name, 2, primary["proposal_id"])
        witness = dict(domain_id=name, source_id="guide", sha256=doc["sha256"], locator="p2", quote=support)
        claim = dict(term_id="reserve", definition_sha256=hashlib.sha256(definition.encode()).hexdigest(),
                     claim_id="operator", question="Who selects it?", witnesses=[witness])
        preview = store.execute("preview_glossary_support", dict(domain_id=name, expected_revision=3, changes=[claim]))
        store.execute("apply_glossary_support", dict(domain_id=name, expected_revision=3, proposal_id=preview["proposal_id"]))
    return store


def exported(store, domain, revision):
    pdf = build_domain_report(approved_fixture(report_snapshot(store, domain, revision)))
    blob, info = export_report(store, domain, revision, format="glossary_zip")
    assert info["filename"] == f"{domain}-r{revision}-glossary.zip" and info["size_bytes"] == len(blob)
    text = " ".join(" ".join(p.extract_text().split()) for p in PdfReader(BytesIO(pdf)).pages)
    with ZipFile(BytesIO(blob)) as z:
        terms = json.loads(z.read("glossary/supporting-passages.json"))["terms"]
    return text, blob, terms


def test_pdf_and_self_verifying_archive_use_one_revision_and_isolate_shared_ids(catalog, tmp_path):
    for domain, expected, foreign in [
        ("library", "The librarian fills", "dispatcher"),
        ("transport", "The dispatcher chooses", "librarian"),
    ]:
        text, blob, terms = exported(catalog, domain, 4)
        assert expected in text and foreign not in text and "Who selects it?" in text
        assert "Supporting source 01" in text and terms["reserve"]["supporting_passages"][0]["term_id"] == "reserve"
        assert blob == export_report(catalog, domain, 4, format="glossary_zip")[0]
        verified = verify_glossary_archive(BytesIO(blob), domain, 4)
        assert verified == dict(domain_id=domain, domain_revision=4, terms=1, documents=1,
                                primary_citations=1, supporting_citations=1, pending_reviews=0)
        path = tmp_path / (domain + ".zip")
        path.write_bytes(blob)
        cli = subprocess.run([sys.executable, "-I", str(path), "--domain", domain, "--revision", "4"],
                             capture_output=True, text=True, check=True)
        assert json.loads(cli.stdout) == verified
        with pytest.raises(ValueError, match="Different glossary domain"):
            verify_glossary_archive(BytesIO(blob), "another-domain", 4)
        with pytest.raises(ValueError, match="Different glossary revision"):
            verify_glossary_archive(BytesIO(blob), domain, 9)


def test_recrawl_and_uncited_definition_show_status_and_withhold_old_text(catalog):
    catalog.semantic._save_web_pages("library", 4, [captured("Updated guidance.", "A new unrelated procedure.")])
    catalog.domain_action("library", "add", 5, {"kind": "glossary", "id": "draft", "title": "Draft term",
                                              "description": "An editorial working definition."})
    text, blob, terms = exported(catalog, "library", 6)
    assert "A newer source version is available" in text and "No source passage is registered" in text
    assert "The librarian fills a request" not in text
    assert terms["reserve"]["definition_status"] == "historical_verified"
    assert terms["reserve"]["definition_citation"] is None and terms["reserve"]["supporting_passages"] == []
    assert terms["reserve"]["review_issues"][0]["reason"] == "historical_verified"
    assert terms["draft"]["definition_status"] == "uncited"
    assert verify_glossary_archive(BytesIO(blob))["documents"] == 0
    with pytest.raises(ValueError):
        export_report(catalog, "library", 4, format="glossary_zip")


def test_pdf_groups_by_claim_identity_and_keeps_all_citations(catalog):
    domain = "library"
    _, _, terms = exported(catalog, domain, 4)
    entry = terms["reserve"]
    original = entry["supporting_passages"][0]
    question = original["question"]
    fields = ("domain_id", "source_id", "sha256", "locator", "quote")
    operator = {field: original[field] for field in fields}
    definition = dict(domain_id=domain, **{field: entry["definition_citation"][field] for field in fields[1:]})
    claim = dict(term_id="reserve", definition_sha256=entry["definition_sha256"], question=question)
    changes = [
        dict(claim, claim_id="operator", witnesses=[operator, definition]),
        dict(claim, claim_id="requester", witnesses=[definition]),
    ]
    preview = catalog.execute("preview_glossary_support", dict(domain_id=domain, expected_revision=4, changes=changes))
    catalog.execute("apply_glossary_support", dict(domain_id=domain, expected_revision=4, proposal_id=preview["proposal_id"]))
    text, _, terms = exported(catalog, domain, 5)
    definitions, validation = text.split("Validation questions", 1)
    assert definitions.count(question) == validation.count(question) == 2
    assert question + " · operator" in definitions and question + " · requester" in definitions
    assert definitions.count("Supporting source 01") == 3
    assert question + " · reserve / operator" in validation and question + " · reserve / requester" in validation
    assert validation.count("Expected sources") == 2
    assert len(terms["reserve"]["supporting_passages"]) == 3
    other, _, _ = exported(catalog, "transport", 4)
    assert all(part.count(question) == 1 for part in other.split("Validation questions", 1))
    assert " · requester" not in other


@pytest.mark.parametrize(("part", "error"), [
    ("domain", "different term or domain"),
    ("definition", "Definition digest mismatch"),
    ("document", "Document digest mismatch"),
    ("locator", "Unresolved or ambiguous passage"),
    ("quote", "Unresolved passage or quotation"),
    ("read", "Document read coordinates"),
])
def test_tampered_archive_is_rejected(catalog, part, error):
    blob, _ = export_report(catalog, "library", 4, format="glossary_zip")
    modified = BytesIO()
    with ZipFile(BytesIO(blob)) as original, ZipFile(modified, "w") as changed:
        for name in original.namelist():
            raw = original.read(name)
            if name == "glossary/supporting-passages.json":
                obj = json.loads(raw)
                term = obj["terms"]["reserve"]
                cite = term["supporting_passages"][0]
                if part == "domain":
                    term["domain_id"] = "transport"
                elif part == "definition":
                    term["definition"] = "A substituted meaning."
                elif part in {"locator", "quote"}:
                    cite[part] = "Substitution"
                elif part == "read":
                    cite["read_domain_document"]["domain_id"] = "transport"
                raw = json.dumps(obj).encode()
            elif name.startswith("glossary/sources/") and part == "document":
                obj = json.loads(raw)
                obj["passages"][0]["text"] = "A substituted book."
                raw = json.dumps(obj).encode()
            changed.writestr(name, raw)
    with pytest.raises(ValueError, match=error):
        verify_glossary_archive(modified)
