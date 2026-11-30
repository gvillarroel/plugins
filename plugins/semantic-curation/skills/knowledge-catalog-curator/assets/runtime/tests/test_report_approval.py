from io import BytesIO

import pytest
from pypdf import PdfReader
from report_navigation import flat_outline
from test_domain_report import approved_fixture, record, snapshot
from test_topic_exports import catalog  # noqa: F401

from knowledge_catalog.domain_report import build_domain_report, export_report, report_snapshot
from knowledge_catalog.domain_report_approval import project_edition


def contents(pdf):
    return " ".join(" ".join(page.extract_text().split()) for page in pdf.pages)


@pytest.mark.parametrize("detailed", [False, True])
def test_both_editions_preserve_the_pending_count_and_protect_citations_and_destinations(detailed):
    url = "https://example.org/unreleased-guidance"
    proof = dict(source_id="memo", sha256="a"*64, quote="A private quoted sentence.", locator="Confidential page", relation="is_a", target_id="parent")
    data = snapshot([
        record("context", "operating", "Operating context", description="Published context."),
        record("context", "draft", "Unreleased plan", description="A private context."),
        record("source", "memo", "Unreleased guidance", reference=url, document={"url": url, "sha256": "a"*64}),
        record("ontology", "parent", "Published asset"),
        record("ontology", "child", "Published subtype", evidence=proof),
        record("glossary", "draft", "Unreleased competency", description="A private definition.", reference=url),
        record("glossary", "published", "Public concept", description="Published definition.", reference=url),
    ])
    data["catalog_class_witnesses"] = {"child": proof}
    data = approved_fixture(data, ["record/context/draft", "record/source/memo", "record/glossary/draft"])
    approved = PdfReader(BytesIO(build_domain_report(data, include_specimens=detailed)))
    combined = PdfReader(BytesIO(build_domain_report(data, include_specimens=detailed, approval_filter="all")))
    for pdf in (approved, combined):
        assert all("Pending definitions: 1" in page.extract_text() and
                   "Context: Partially approved (1 approved, 1 pending)" in page.extract_text() for page in pdf.pages)
        page_ids = {p.indirect_reference.idnum for p in pdf.pages}
        assert all(a.get_object()["/Dest"][0].idnum in page_ids for p in pdf.pages
                   for a in p.get("/Annots", []) if "/Dest" in a.get_object())
    hidden = ["Unreleased plan", "Unreleased guidance", "Unreleased competency", "A private definition.",
              "A private quoted sentence.", "Confidential page", url]
    assert not any(text in contents(approved) for text in hidden)
    assert "Published subtype" in contents(approved) and "Published definition." in contents(approved)
    assert "Unreleased competency" in contents(combined) and "Includes pending" in contents(combined)
    assert "Published subtype" in contents(combined) and "Published definition." in contents(combined)
    assert all(a.get_object().get("/A", {}).get("/URI") != url for p in approved.pages for a in p.get("/Annots", []))
    assert project_edition(data, "approved")[0]["catalog_class_witnesses"] == {}


def test_partial_topic_preserves_an_approved_arrow_and_hides_other_nodes_questions_and_observations(catalog):
    data = report_snapshot(catalog, "tools")
    prefix = "topic/task-runtimes/"
    src = data["ontology_models"]["task-runtimes"]
    src["model"]["questions"] = ["New and unreviewed question?"]
    next(c for c in src["model"]["concepts"] if c["id"] == "router").update(label="Secret router", definition="Secret routing criteria.")
    data = approved_fixture(data, [prefix + "analysis", prefix + "concept/router"])
    for detailed in (False, True):
        pdf = PdfReader(BytesIO(build_domain_report(data, include_specimens=detailed)))
        text = contents(pdf)
        assert "Secret router" not in text and "Secret routing criteria." not in text
        assert "New and unreviewed question?" not in text
        assert "Worker" in text and "Task" in text and "executes" in text
        assert "Source vocabulary" not in [d.title for d in flat_outline(pdf)]
    hidden = approved_fixture(data, [prefix + "analysis", prefix + "relation/worker/executes/task"])
    view = project_edition(hidden, "approved")[0]["ontology_models"]["task-runtimes"]
    assert view["model"]["relations"] == [] and not view["model"]["specimen_cases"]


def test_unreviewed_old_snapshot_is_pending_and_evidence_archive_is_explicit(catalog):
    data = snapshot([record("glossary", "unreviewed", "An unreviewed term")])
    approved = PdfReader(BytesIO(build_domain_report(data)))
    assert "Pending definitions: 1" in contents(approved) and "An unreviewed term" not in contents(approved)
    assert "Editorial workspace" in approved.pages[0].extract_text()
    assert "Google BigQuery editorial ledger" not in contents(approved)
    for mode in ("approved", "pending_changes", "all"):
        with pytest.raises(ValueError, match="applies to PDF"):
            export_report(catalog, "tools", format="glossary_zip", approval_filter=mode)
    with pytest.raises(ValueError, match="approval filter"):
        build_domain_report(data, approval_filter="anything")


@pytest.mark.parametrize("format", ["pdf", "pdf_with_specimens"])
def test_pending_changes_preserve_two_versions_and_deletions_until_approval(tmp_path, format):
    from test_content_approval import approve
    from knowledge_catalog.domains import DomainStore

    store = DomainStore(tmp_path / "review.sqlite")
    store.request_domain("lending", "Lending", description="Rules for borrowers.")
    loan = dict(kind="glossary", id="loan", title="Loan period",
                description="A loan lasts fourteen calendar days.", reference="https://example.org/old")
    fine = dict(kind="glossary", id="fine", title="Late fee", description="A charge for overdue loans.")
    untouched = dict(kind="glossary", id="card", title="Membership card", description="Proof of membership.")
    for n, row in enumerate((loan, fine, untouched), 1):
        store.domain_action("lending", "add", n, row)
    approve(store, "lending", 4, baseline=True)
    empty, _ = export_report(store, "lending", 5, format=format, approval_filter="pending_changes")
    empty_pdf = PdfReader(BytesIO(empty))
    assert len(empty_pdf.pages) == 1 and "No pending changes at this revision." in contents(empty_pdf)
    store.domain_action("lending", "edit", 5, {**loan, "description": "A loan lasts twenty-one calendar days.",
                                               "reference": "https://example.org/new"})
    store.domain_action("lending", "remove", 6, dict(kind="glossary", id="fine"))
    store.domain_action("lending", "add", 7, dict(kind="glossary", id="renewal", title="Renewal",
                                                  description="A borrower extends an active loan."))
    blob, metadata = export_report(store, "lending", 8, format=format, approval_filter="pending_changes")
    draft, info = export_report(store, "lending", 8, format=format, approval_filter="all")
    assert draft != blob and info["approval_filter"] == "all" and info["filename"].endswith("-including-pending.pdf")
    combined = contents(PdfReader(BytesIO(draft)))
    assert "Proof of membership." in combined and "twenty-one calendar days" in combined and "Renewal" in combined
    assert "fourteen calendar days" not in combined and "Late fee" not in combined
    assert metadata["approval_filter"] == "pending_changes"
    assert metadata["changes"] == {"added": 1, "modified": 1, "deleted": 1}
    assert metadata["filename"].endswith("-pending-changes.pdf")
    pdf = PdfReader(BytesIO(blob))
    text = contents(pdf)
    assert "1 addition · 1 modification · 1 deletion" in text
    assert "1 Addition 1 Modification 1 Deletion" in text
    assert "Previously approved · A loan lasts fourteen calendar days." in text
    assert "If accepted · A loan lasts twenty-one calendar days." in text
    assert "A charge for overdue loans." in text and "This entry will be removed." in text
    assert "A borrower extends an active loan." in text
    assert "Membership card" not in text and "Proof of membership." not in text
    assert "https://example.org/old" in text and "https://example.org/new" in text
    assert all("Pending definitions: 3" in p.extract_text() for p in pdf.pages)
    approved, _ = export_report(store, "lending", 8, format=format)
    published = contents(PdfReader(BytesIO(approved)))
    assert "fourteen calendar days" in published and "Late fee" in published and "Membership card" in published
    assert "twenty-one" not in published and "Renewal" not in published
    approve(store, "lending", 8, keys=["record/glossary/loan", "record/glossary/fine"])
    approved, _ = export_report(store, "lending", 9, format=format)
    published = contents(PdfReader(BytesIO(approved)))
    assert "twenty-one calendar days" in published and "Late fee" not in published and "Renewal" not in published


def test_word_diff_preserves_markup_safety_and_marks_only_changed_words():
    from knowledge_catalog.domain_report_delta import _marked_text

    left, right = _marked_text("Same <original> text.", "Same <proposed> text.")
    assert 'Same &lt;<font' in left and 'Same &lt;<font' in right
    assert "<strike>original</strike>" in left and "<u>proposed</u>" in right
    assert "&gt; text." in left and "&gt; text." in right


def test_empty_full_draft_describes_the_last_pending_deletion(tmp_path):
    from test_content_approval import approve
    from knowledge_catalog.domains import DomainStore

    store = DomainStore(tmp_path / "domain.db")
    store.request_domain("terms", "Terms")
    store.domain_action("terms", "add", 1, {"kind": "glossary", "id": "last", "title": "Last term"})
    approve(store, "terms", 2, baseline=True)
    store.domain_action("terms", "remove", 3, {"kind": "glossary", "id": "last"})
    draft, _ = export_report(store, "terms", 4, approval_filter="all")
    approved, _ = export_report(store, "terms", 4)
    assert "current draft is empty after 1 proposed removal." in contents(PdfReader(BytesIO(draft)))
    assert "Last term" in contents(PdfReader(BytesIO(approved)))


def test_candidate_appears_in_the_proposed_section_and_moves_to_the_reader_after_approval(catalog):
    from test_content_approval import approve
    from test_domain_ontology import revision

    approve(catalog, "tools", revision(catalog), baseline=True)
    record = dict(kind="taxonomy", subtype="Product profile", id="delta-runtime", title="Delta runtime",
                  description="A driver for satellite tasks.")
    catalog.domain_action("tools", "add", revision(catalog), record)
    delta, _ = export_report(catalog, "tools", approval_filter="pending_changes")
    approved, _ = export_report(catalog, "tools")
    assert "Report section · Products awaiting comparison" in contents(PdfReader(BytesIO(delta)))
    assert "A driver for satellite tasks." not in contents(PdfReader(BytesIO(approved)))
    approve(catalog, "tools", revision(catalog), keys=["record/taxonomy/delta-runtime"])
    result, _ = export_report(catalog, "tools")
    pdf = PdfReader(BytesIO(result))
    section = next(d for d in flat_outline(pdf) if d.title == "Products awaiting comparison")
    assert "A driver for satellite tasks." in pdf.pages[pdf.get_destination_page_number(section)].extract_text()
    study = report_snapshot(catalog, "tools")["ontology_models"]["task-runtimes"]
    assert record["id"] not in {s["id"] for s in study["subjects"]}


def test_source_front_matter_is_readable_and_preserved_in_the_technical_edition():
    summary = 'The package used by clients.'
    data = snapshot([record("source", "guide", "SDK guide", description=f'description: "{summary}" kind: "package"')])
    reader = contents(PdfReader(BytesIO(build_domain_report(data, approval_filter="pending_changes"))))
    technical = contents(PdfReader(BytesIO(build_domain_report(data, include_specimens=True, approval_filter="pending_changes"))))
    assert summary in reader and 'kind: "package"' not in reader
    assert 'kind: "package"' in technical
