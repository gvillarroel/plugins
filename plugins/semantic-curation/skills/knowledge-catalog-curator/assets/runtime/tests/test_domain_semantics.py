import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest

from knowledge_catalog import web_corpus
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore


def page(text="Users can label controls."):
    return dict(
        id="web-control",
        url="https://www.w3.org/WAI/example/",
        title="Controls",
        language="en",
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        fetched_at="2026-04-01T12:00:00Z",
        passages=[{"locator": "p1", "text": text}],
    )


def change(kind="glossary", id="label", **extra):
    return dict(
        kind=kind,
        id=id,
        title="Etiqueta",
        description="Nombre de un control.",
        source_id="web-control",
        locator="p1",
        quote="label controls",
        **extra,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "catalog.sqlite")
    for key in ("padre", "hijo"):
        store.request_domain(key, key, parent_id="padre" if key == "hijo" else None)
    monkeypatch.setattr(web_corpus, "crawl_pages", lambda *a, **k: [page()])
    result = store.execute(
        "crawl_domain_documents", dict(domain_id="hijo", expected_revision=1, seed_url=page()["url"])
    )
    assert result["domain"]["revision"] == 2 and result["changed"] == ["web-control"]
    return store


def test_scoped_read_capture_pagination_and_idempotent_reprocessing(env):
    sem = env.semantic
    first = sem.read_domain_document("hijo", "web-control", limit=5)
    second = sem.read_domain_document("hijo", "web-control", offset=first["next_offset"])
    assert (first["passages"][0]["text"] + second["passages"][0]["text"]) == page()["text"]
    with pytest.raises(ValueError):
        sem.read_domain_document("padre", "web-control")
    again = sem.crawl_domain_documents("hijo", 2, page()["url"])
    assert again["changed"] == [] and again["domain"]["revision"] == 2
    assert env.open_domain("hijo")["items"][0]["document"]["sha256"] == page()["sha256"]
    assert env.open_domain("padre")["items"] == []


def test_context_uses_pinned_domain_evidence_and_rejects_classification_edges(env):
    api = domain_tools(env)
    context = change("context", "using-a-control")
    with pytest.raises(ValueError):
        api["preview_semantic_changes"]("padre", 1, [context])
    for invalid in ({**context, "quote": "missing statement"},
                    {**context, "relation": "broader", "target_id": "using-a-control"}):
        with pytest.raises(ValueError):
            api["preview_semantic_changes"]("hijo", 2, [invalid])
    proposal = api["preview_semantic_changes"]("hijo", 2, [context])
    assert proposal["counts_after"]["context"] == 1
    assert env.open_domain("hijo")["domain"]["counts"]["context"] == 0
    api["apply_semantic_changes"]("hijo", 2, proposal["proposal_id"])
    row, = (r for r in env.open_domain("hijo")["items"] if r["kind"] == "context")
    assert row["subtype"] == "Domain context"
    assert (row["evidence"]["quote"], row["evidence"]["sha256"]) == (context["quote"], page()["sha256"])
    assert env.open_domain("padre")["items"] == []


def test_feature_assessment_requires_domain_subject_unique_pair_and_exact_evidence(env):
    from knowledge_catalog.domain_google_export import ASSESSMENT_SCHEMA, google_package

    sem = env.semantic
    finding = change("taxonomy", "agent-cloud", relation="broader", target_id="cloud",
                     assessment={"subject_id": "agent", "state": "conditional"})
    staged = sem.preview_semantic_changes("hijo", 2, [finding, change("taxonomy", "cloud"),
                                                       change("taxonomy", "agent")])
    sem.apply_semantic_changes("hijo", 2, staged["proposal_id"])
    item = next(x for x in env.open_domain("hijo")["items"] if x["id"] == "agent-cloud")
    assert item["assessment"] == finding["assessment"]
    assert item["evidence"]["quote"] == finding["quote"]
    assert not env.open_domain("padre")["items"]
    for invalid in ({**finding, "id": "duplicate"},
                    {**finding, "assessment": {"subject_id": "foreign", "state": "documented"}},
                    {**finding, "quote": "absent"}):
        with pytest.raises(ValueError):
            sem.preview_semantic_changes("hijo", 3, [invalid])
    assert env.open_domain("hijo")["domain"]["revision"] == 3
    _, data = google_package(env, "hijo", "example-project", "us-central1")
    import json
    assert json.loads(data["items.schema.json"]) == ASSESSMENT_SCHEMA
    row = next(row for line in data["items.ndjson"].splitlines()
               if (row := json.loads(line))["id"] == "agent-cloud")
    assert row["assessment"] == finding["assessment"]


def test_quality_reader_checks_pinned_quotes_and_keeps_domains_and_assessments_distinct(env):
    tools = domain_tools(env)
    edits = [
        change("glossary", "label"),
        change("ontology", "base"),
        change("ontology", "child", relation="is_a", target_id="base"),
        change("taxonomy", "surface"),
        change("taxonomy", "control"),
        change("taxonomy", "finding", relation="broader", target_id="control",
               assessment={"subject_id": "surface", "state": "conditional"}),
    ]
    staged = tools["preview_semantic_changes"](domain_id="hijo", expected_revision=2, changes=edits)
    tools["apply_semantic_changes"](domain_id="hijo", expected_revision=2, proposal_id=staged["proposal_id"])
    read = tools["read_domain_quality"]
    assert read(domain_id="padre")["catalog"]["glossary"]["catalog_records"] == 0
    first = read(domain_id="hijo", expected_revision=3, area="taxonomy", limit=1)
    assert first["next_offset"] == 1 and first["total"] == 3
    assert first["catalog"]["taxonomy"]["subject_assessments"] == 1
    assert first["catalog"]["taxonomy"]["broader_edges"] == 1
    assert first["catalog"]["taxonomy"]["citations"] == {"verbatim": 3}
    assert first["catalog"]["ontology"]["is_a_edges"] == 1
    classes = read(domain_id="hijo", expected_revision=3, area="ontology")["rows"]
    assert {c["id"]: c["is_a_id"] for c in classes} == {"base": None, "child": "base"}
    env.semantic._save_web_pages("hijo", 3, [page("Updated text without the old citation.")])
    with pytest.raises(ValueError):
        read(domain_id="hijo", expected_revision=3, area="taxonomy", offset=1)
    glossary = read(domain_id="hijo", area="glossary")
    assert glossary["rows"][0]["citation_status"] == "verbatim"
    assert glossary["rows"][0]["source_is_current"] is False
    with env._transaction(write=True) as conn:
        conn.execute("UPDATE semantic_evidence SET quote='A fabricated quotation.' WHERE domain_id='hijo' AND kind='glossary'")
    assert read(domain_id="hijo", area="glossary")["rows"][0]["citation_status"] == "quotation_mismatch"
    with env._transaction(write=True) as conn:
        conn.execute(
            """UPDATE domain_documents SET passages=json_insert(passages, '$[#]',
               json_object('locator','extra','text','Text added after capture.'))
               WHERE domain_id='hijo' AND current=0"""
        )
    assert read(domain_id="hijo", area="glossary")["rows"][0]["citation_status"] == "document_digest_mismatch"


def test_proposal_roundtrip_typed_mcp_scoped_edges_and_retry(env):
    tools = domain_tools(env)
    candidate = [
        change("taxonomy", "label", relation="broader", target_id="control"),
        change("taxonomy", "control"),
        change(),
    ]
    staged = tools["preview_semantic_changes"](domain_id="hijo", expected_revision=2, changes=candidate)
    assert staged["counts_before"]["taxonomy"] == 0 and staged["counts_after"]["taxonomy"] == 2
    assert env.open_domain("hijo")["domain"]["counts"]["glossary"] == 0
    with pytest.raises(ValueError):
        tools["apply_semantic_changes"](
            domain_id="padre", expected_revision=2, proposal_id=staged["proposal_id"]
        )

    def apply():
        return tools["apply_semantic_changes"](
            domain_id="hijo", expected_revision=2, proposal_id=staged["proposal_id"]
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        receipts = list(executor.map(lambda _: apply(), range(2)))
    assert {r["already_applied"] for r in receipts} == {True, False}
    assert {r["applied_revision"] for r in receipts} == {3}
    items = env.open_domain("hijo")["items"]
    term = next(i for i in items if i["kind"] == "glossary")
    assert term["evidence"]["sha256"] == page()["sha256"] and term["reference"] == page()["url"]
    assert tools["compare_domains"](domain_id="padre", other_domain_id="hijo")["difference"]["taxonomy"] == 2
    assert env.open_domain("padre")["domain"]["revision"] == 1
    candidate[0]["description"] = "Una clasificación más precisa."
    candidate[0].pop("relation")
    candidate[0].pop("target_id")
    staged = env.semantic.preview_semantic_changes("hijo", 3, candidate)
    assert staged["changes"][0]["after"]["evidence"]["target_id"] == "control"
    assert [d["operation"] for d in staged["changes"]] == ["edit", "unchanged", "unchanged"]
    env.domain_action("hijo", "update", 3, {"description": "Edición concurrente"})
    with pytest.raises(ValueError, match="revision"):
        env.semantic.apply_semantic_changes("hijo", 3, staged["proposal_id"])
    assert env.open_domain("hijo")["items"] == items


def test_refresh_preserves_historical_evidence(env, monkeypatch):
    sem = env.semantic
    staged = sem.preview_semantic_changes("hijo", 2, [change()])
    sem.apply_semantic_changes("hijo", 2, staged["proposal_id"])
    newer = page("A completely different passage.")
    monkeypatch.setattr(web_corpus, "crawl_pages", lambda *a, **k: [newer])
    assert sem.crawl_domain_documents("hijo", 3, page()["url"])["domain"]["revision"] == 4
    source = sem.read_domain_document("hijo", "web-control")
    assert source["passages"][0]["text"] == newer["text"]
    item = next(i for i in env.open_domain("hijo")["items"] if i["kind"] == "glossary")
    original = sem.read_domain_document("hijo", "web-control", sha256=item["evidence"]["sha256"])
    assert item["evidence"]["quote"] in original["passages"][0]["text"]
    with pytest.raises(ValueError, match="verbatim"):
        sem.preview_semantic_changes("hijo", 4, [change()])


def test_web_document_operator_assignments_keep_provenance_and_scope(env):
    env.domain_action("padre", "add", 1, {"kind": "operator", "id": "curador", "title": "Responsable padre"})
    assignment = {
        "kind": "source",
        "id": "web-control",
        "operator_id": "curador",
        "access": "Mesa del dominio",
    }
    with pytest.raises(ValueError, match="same domain"):
        env.domain_action("hijo", "edit", 2, assignment)
    env.domain_action("hijo", "add", 2, {"kind": "operator", "id": "curador", "title": "Responsable hijo"})
    result = env.domain_action("hijo", "edit", 3, assignment)
    source = next(i for i in result["items"] if i["kind"] == "source")
    assert source["operator_id"] == "curador" and source["origin"] == "web"
    assert source["document"]["sha256"] == page()["sha256"]
    with pytest.raises(ValueError):
        env.domain_action("hijo", "edit", 4, {**assignment, "description": "Cambiar el contenido"})


def test_invalid_batch_and_legacy_mutation_guards(env, monkeypatch):
    sem = env.semantic
    invalid = [
        [change(), {**change("glossary", "otra"), "quote": "invented"}],
        [change("taxonomy", "rama", relation="broader", target_id="raiz")],
        [
            change("ontology", "raiz", relation="is_a", target_id="rama"),
            change("ontology", "rama", relation="is_a", target_id="raiz"),
        ],
        [change("taxonomy", "rama", relation="is_a", target_id="rama")],
        [{**change(), "domain_id": "padre"}],
    ]
    for batch in invalid:
        with pytest.raises(ValueError):
            sem.preview_semantic_changes("hijo", 2, batch)
        assert env.open_domain("hijo")["domain"]["revision"] == 2
    staged = sem.preview_semantic_changes("hijo", 2, [change()])
    sem.apply_semantic_changes("hijo", 2, staged["proposal_id"])
    for key in ({"kind": "source", "id": "web-control"}, {"kind": "glossary", "id": "label"}):
        for action in ("edit", "remove"):
            with pytest.raises(ValueError):
                env.domain_action("hijo", action, 3, key)
    sem.crawl_domain_documents("padre", 1, page()["url"])
    bad = {**page(), "id": "web-other", "sha256": "a" * 64}
    monkeypatch.setattr(web_corpus, "crawl_pages", lambda *a, **k: [page("changed"), bad])
    with pytest.raises(ValueError):
        sem.crawl_domain_documents("padre", 2, page()["url"])
    assert sem.read_domain_document("padre", "web-control")["document"]["sha256"] == page()["sha256"]
    assert env.open_domain("padre")["domain"]["revision"] == 2
