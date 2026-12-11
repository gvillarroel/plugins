import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from reader import consumption, find_domains


ALPHA = dict(id="alpha", title="Science", project="alpha-project", location="us-east1", revision=11)
BETA = dict(id="beta", title="Science", project="beta-project", location="us-central1", revision=7)
KEY = "record/source/manual"
SHA = "a" * 64
GROUP = "projects/alpha-project/locations/us-east1/entryGroups/kc-alpha-r8-example"
CANON = GROUP.replace("alpha-project", "123456789")
SOURCE = dict(domain_id="alpha", kind="source", id="manual", reference="https://alpha.example/approved",
              access="Request access from the documentation team.",
              document={"source_id": "manual", "url": "https://alpha.example/approved", "sha256": SHA})
MISSING = "No Google approval snapshot is registered for domain alpha. Use domains import-google to synchronize that revision."


def digest(item):
    return hashlib.sha256(json.dumps([item, []], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def book(status="approved", item=None, change=None):
    return dict(domain_id="alpha", revision=8, category="source", label="Manual", content_key=KEY,
                approval_status=status, is_definition=False, change=change, value=[item or SOURCE, []],
                catalog_entry=CANON + "/entries/group-owned-row")


def cloud(*rows):
    return {"origin": "verified_bigquery_table", "domain_id": "alpha", "revision": 8, "local_revision": 11,
            "project": ALPHA["project"], "location": ALPHA["location"], "scope_mode": "entry_group",
            "entry_group": GROUP, "entry_group_uid": "group-uid",
            "catalog_index": {"entry_group": CANON, "entry_group_uid": "group-uid"},
            "dataset": "//bigquery.googleapis.com/projects/alpha-project/datasets/kc_alpha_r8_112233445566",
            "table": "editorial_content_v1", "rows": list(rows), "total": len(rows), "offset": 0, "limit": 25}


def local(status, item=SOURCE, change=None):
    return dict(status=status, category="source", label="Manual", key=KEY, is_definition=False,
                change=change, content_sha256=digest(item), evidence=[])


class Catalog:
    def __init__(self, google, review=None, snapshot_item=SOURCE):
        self.google = google
        self.review = review or []
        self.item = snapshot_item
        self.calls = []

    async def __call__(self, name, args):
        self.calls.append((name, args.copy()))
        if name == "list_domains":
            return {"domains": [ALPHA, BETA]}
        assert args["domain_id"] == "alpha"
        if name == "read_google_domain_content":
            if isinstance(self.google, BaseException):
                raise self.google
            return self.google
        if name == "review_domain_content":
            rows = [r for r in self.review if args["status"] in ("all", r["status"])]
            return dict(domain_id="alpha", revision=11, rows=rows, total=len(rows), offset=0, limit=25)
        assert name == "open_domain"
        return {"domain": ALPHA, "items": [self.item] if self.item else [],
                "content_review": {"revision": 11, "domain_id": "alpha",
                                   "entries": {r["key"]: {"status": r["status"]} for r in self.review}}}


def consume(catalog, ref="alpha", **args):
    return asyncio.run(consumption(catalog, ref, **args))


def test_review_flags_are_version_specific_and_missing_historical_flags_remain_unknown():
    base = {**book(), "is_definition": True, "is_context": False}
    pending = {**book("pending", change="modified"), "is_definition": False, "is_context": True}
    out = consume(Catalog(cloud(base, pending)), kind="all", status="all")
    assert [(r["approval_status"], r["is_definition"], r["is_context"]) for r in out["records"]] == [
        ("approved", True, False), ("pending", False, True)]
    historical = {k: v for k, v in base.items() if k not in ("is_definition", "is_context")}
    old = consume(Catalog(cloud(historical)))["records"][0]
    assert "is_definition" not in old and "is_context" not in old
    with pytest.raises(ValueError, match="filter"):
        consume(Catalog(cloud({**base, "is_definition": "false"})), kind="definition")


def test_taxonomy_uses_its_reviewed_value_and_keeps_absent_parents_and_legacy_values_explicit():
    def classification(key, evidence, state="pending", change="added"):
        item = dict(domain_id="alpha", kind="taxonomy", id=key, title=key, subtype="Research focus", evidence=evidence)
        return {**book(state, item, change), "content_key": "record/taxonomy/" + key,
                "category": "taxonomy", "content_sha256": digest(item)}

    root = classification("root", {})
    broader = classification("child", {"relation": "broader", "target_id": "outside"})
    related = classification("related", {"relation": "related", "target_id": "root"})
    malformed = classification("invalid", {"relation": "broader", "target_id": "../neighbor"})
    archived = {**classification("retained", {}, "approved", None), "value": None}
    deleted = {**classification("retired", {}, change="deleted"), "value": None, "content_sha256": None}
    source = Catalog(cloud(root, broader, related, malformed, archived, deleted))
    answer = consume(source, kind="taxonomy", status="all", origin="google", revision=8)
    assert [r["taxonomy_link"]["state"] for r in answer["records"]] == [
        "no_broader_assertion", "asserted", "no_broader_assertion", "invalid_broader", "value_unavailable", "deleted"]
    assert answer["records"][1]["taxonomy_link"] == {
        "state": "asserted", "id": "child", "subtype": "Research focus", "broader_id": "outside"}
    assert "broader_id" not in answer["records"][2]["taxonomy_link"]
    assert not any(r.get("taxonomy_link") for r in consume(source, kind="all", status="all")["records"])
    assert [name for name, _ in source.calls] == ["list_domains", "read_google_domain_content"] * 2

    with pytest.raises(ValueError, match="recorded SHA-256"):
        consume(Catalog(cloud({**broader, "content_sha256": "a" * 64})), kind="taxonomy", status="pending")
    bad = deepcopy(broader)
    bad["value"][0]["domain_id"] = "beta"
    with pytest.raises(ValueError, match="selected domain"):
        consume(Catalog(cloud(bad)), kind="taxonomy", status="pending")


@pytest.mark.parametrize("ref", ["Science", "  SCIENCE  "])
def test_duplicate_title_requires_a_choice_and_preserves_project(ref):
    catalog = Catalog(cloud(book()))
    ambiguous = consume(catalog, ref)
    assert ambiguous["state"] == "ambiguous"
    assert {r["project"] for r in ambiguous["choices"]} == {"alpha-project", "beta-project"}
    assert [c[0] for c in catalog.calls] == ["list_domains"]
    assert consume(catalog, ref, project="alpha-project")["domain"]["id"] == "alpha"
    assert consume(catalog, "@alpha", project="beta-project")["state"] == "not_found"
    assert consume(catalog, "al")["state"] == "not_found"


def test_directory_pagination_and_id_priority():
    async def listing(name, args):
        return {"domains": [{**ALPHA, "id": "aaa", "title": "Alpha"}, ALPHA]}
    page = asyncio.run(find_domains(listing, "alpha", limit=1))
    assert page["domains"][0]["id"] == "alpha" and page["next_offset"] == 1 and page["total"] == 2
    assert asyncio.run(find_domains(listing, "@alpha", offset=1))["domains"][0]["id"] == "aaa"


def test_natural_language_discovery_prefers_exact_id_alias_and_requires_every_word():
    async def listing(name, args):
        assert name == "list_domains"
        return {"domains": [
            {**ALPHA, "id": "cambio-climatico", "title": "Calentamiento"},
            {**ALPHA, "id": "clima", "title": "Cambio climático local"},
            {**ALPHA, "id": "riesgo-climatico", "title": "Cambio y adaptación"},
            {**ALPHA, "id": "cambio", "title": "Cambios locales"},
            {**BETA, "id": "cambio-climatico", "title": "Región diferente"},
        ]}

    def search(query, offset=0):
        page = asyncio.run(find_domains(listing, query, project=ALPHA["project"], limit=2, offset=offset))
        assert all(row["project"] == ALPHA["project"] for row in page["domains"])
        return [row["id"] for row in page["domains"]]

    assert search("Cambio  CLIMÁTICO") == ["cambio-climatico", "clima"]
    assert search("Cambio  CLIMÁTICO", offset=2) == ["riesgo-climatico"]
    assert search("adaptacion cambio") == ["riesgo-climatico"]
    assert not search("@adaptacion cambio")
    assert not search("adaptacion salud")
    assert consume(listing, "adaptacion cambio", project=ALPHA["project"])["state"] == "not_found"


@pytest.mark.parametrize("ref", ["alpha", "@alpha", "kc-domain://catalog/alpha"])
def test_cloud_latest_pins_mcp_catalog_table_and_document(ref):
    catalog = Catalog(cloud(book()))
    result = consume(catalog, ref, kind="source")
    assert result["origin"] == "google_snapshot" and result["revision"] == 8 and result["newer_local_revision"]
    assert "expected_revision" not in catalog.calls[-1][1]
    targets = result["targets"]
    assert targets["mcp"]["arguments"] == dict(domain_id="alpha", expected_revision=8, status="approved",
                                               kind="source", limit=25, offset=0, include_values=True)
    assert targets["catalog"]["entry_group_uid"] == "group-uid"
    assert targets["mcp"]["server"] == "catalog-domains"
    assert targets["bigquery"]["table"] == "alpha-project.kc_alpha_r8_112233445566.editorial_content_v1"
    assert "category = @kind" in targets["bigquery"]["sql"] and targets["bigquery"]["parameters"]["domain_id"] == "alpha"
    record = result["records"][0]
    assert record["catalog_entry"].startswith(CANON)
    assert record["source_references"][0]["reference"] == SOURCE["reference"]
    doc = record["source_references"][1]["workspace_document"]
    assert doc["arguments"] == {"domain_id": "alpha", "source_id": "manual", "sha256": SHA, "expected_revision": 11}
    assert doc["server"] == "catalog-domains"
    assert "value" not in record


def test_data_domain_receipt_and_filtered_empty_page():
    catalog = Catalog(cloud())
    binding = "projects/alpha-project/locations/us-east1/dataDomains/alpha"
    catalog.google.update(scope_mode="data_domain", binding=binding, uid="uid", assignment=binding+"/bindings/dataset-xyz")
    result = consume(catalog, revision=8, kind="definition")
    assert result["records"] == [] and result["targets"]["catalog"]["binding"] == binding
    assert "AND is_definition" in result["targets"]["bigquery"]["sql"]
    assert "kind" not in result["targets"]["bigquery"]["parameters"]


def test_effective_approved_and_pending_versions_keep_their_own_references():
    edit = {**SOURCE, "reference": "https://alpha.example/proposed", "document": {}}
    response = cloud(book(), book("pending", edit, "modified"))
    result = consume(Catalog(response), status="all")
    assert [[r["approval_status"], r["source_references"][0]["reference"]] for r in result["records"]] == [
        ["approved", SOURCE["reference"]], ["pending", edit["reference"]]]
    assert "approval_status = @status" not in result["targets"]["bigquery"]["sql"]
    response["rows"][1] = {**book("pending", change="deleted"), "value": None}
    result = consume(Catalog(response), status="all")
    assert result["records"][0]["source_references"] and result["records"][1]["source_references"] == []


def test_duplicate_record_versions_are_not_counted_as_distinct_results():
    for catalog, origin in [(Catalog(cloud(book(), book())), "google"),
                            (Catalog(None, [local("approved"), local("approved")]), "workspace")]:
        with pytest.raises(ValueError, match="duplicate record version"):
            consume(catalog, origin=origin, status="all")


@pytest.mark.parametrize("invalid", [{"offset": False}, {"limit": 25.0}, {"rows": {}}])
def test_malformed_empty_page_cannot_appear_as_a_valid_inventory(invalid):
    with pytest.raises(ValueError, match="inconsistent record page"):
        consume(Catalog({**cloud(), **invalid}))


@pytest.mark.parametrize("edit", [
    {"domain_id": "other"}, {"revision": 9}, {"revision": 8.0}, {"approval_status": "pending"},
    {"category": "context"}, {"catalog_entry": GROUP.replace("alpha-project","foreign-project") + "/entries/row"},
    {"value": [{**SOURCE, "domain_id": "beta"}, []]},
])
def test_foreign_or_misfiltered_row_fails_closed(edit):
    with pytest.raises(ValueError):
        consume(Catalog(cloud({**book(), **edit})), kind="source")


def test_remote_unavailability_or_mismatched_revision_does_not_downgrade():
    for error in ("permission denied", "Google returned an invalid snapshot",
                  MISSING.replace("domain alpha.", "domain alpha at revision 7.")):
        catalog = Catalog(RuntimeError(error))
        with pytest.raises(RuntimeError, match=error[:10]):
            consume(catalog, revision=7)
        assert [name for name, _ in catalog.calls] == ["list_domains", "read_google_domain_content"]
    catalog = Catalog(cloud())
    catalog.google["project"] = "beta-project"
    with pytest.raises(ValueError, match="outside"):
        consume(catalog)
    catalog = Catalog(cloud())
    with pytest.raises(ValueError, match="revision"):
        consume(catalog, revision=7)


def test_unpublished_source_fingerprints_local_locator_and_distinguishes_origin():
    item = deepcopy(SOURCE)
    item["document"]["fetched_at"] = "2026-11-28T00:00:00Z"
    result = consume(Catalog(RuntimeError(MISSING), [local("approved")], item), kind="source")
    assert result["origin"] == "editorial_workspace" and result["revision"] == 11
    assert set(result["targets"]) == {"mcp"} and result["targets"]["mcp"]["tool"] == "review_domain_content"
    assert result["records"][0]["source_references"][0]["reference"] == SOURCE["reference"]


def test_local_edit_or_removal_never_labels_proposed_source_as_approved():
    new = {**SOURCE, "reference": "https://alpha.example/pending", "document": {}}
    catalog = Catalog(RuntimeError(MISSING), [local("pending", new, "modified")], new)
    assert consume(catalog)["records"] == []
    assert "open_domain" not in [name for name, _ in catalog.calls]
    assert consume(catalog, status="pending")["records"][0]["source_references"][0]["reference"] == new["reference"]
    # A backend returning an old approval alongside today's item still cannot substitute its changed URL.
    bad = Catalog(RuntimeError(MISSING), [local("approved")], new)
    r = consume(bad)["records"][0]
    assert r["source_references"] == [] and r["reference_note"]
    deleted = {**local("pending", change="deleted"), "evidence": [{"url": SOURCE["reference"]}]}
    catalog = Catalog(RuntimeError(MISSING), [deleted], None)
    assert consume(catalog)["records"] == []
    assert consume(catalog, status="pending")["records"][0]["source_references"] == []
    assert "open_domain" not in [name for name, _ in catalog.calls]


@pytest.mark.parametrize("ref", ["@bad/id", "https://catalog/alpha", "kc-domain://catalog/alpha?other=1", ""])
def test_no_implicit_fuzzy_or_foreign_reference(ref):
    catalog = Catalog(cloud())
    with pytest.raises(ValueError):
        consume(catalog, ref)
    assert all(name == "list_domains" for name, _ in catalog.calls)


def test_workspace_continuation_pins_identity_and_stops_after_an_edit():
    revision = 11
    calls = []

    async def catalog(name, args):
        calls.append(name)
        if name == "list_domains":
            return {"domains": [{**ALPHA, "revision": revision}]}
        if name == "read_google_domain_content":
            raise RuntimeError(MISSING)
        assert name == "review_domain_content" and args["expected_revision"] == revision
        row = dict(key="domain/description", category="context", label="Scope", status="pending")
        return dict(revision=revision, domain_id="alpha", offset=args["offset"], limit=1, total=2, rows=[row])

    first = consume(catalog, status="pending", kind="context", limit=1)
    next_page = first["next_page"]
    assert next_page["tool"] == "get_domain_consumption" and next_page["server"] == "knowledge-catalog-reader"
    kwargs = next_page["arguments"]
    assert kwargs == dict(reference="kc-domain://catalog/alpha", project="alpha-project", revision=11,
                          origin="workspace", status="pending", kind="context", offset=1, limit=1)
    assert asyncio.run(consumption(catalog, **kwargs))["next_page"] is None
    assert calls.count("read_google_domain_content") == 1
    revision += 1
    with pytest.raises(ValueError, match="revision has changed"):
        asyncio.run(consumption(catalog, **kwargs))


def test_google_only_never_falls_back_and_next_page_uses_same_snapshot():
    catalog = Catalog(RuntimeError(MISSING))
    with pytest.raises(RuntimeError, match="No Google"):
        consume(catalog, origin="google")
    assert [name for name, _ in catalog.calls] == ["list_domains", "read_google_domain_content"]
    data = {**cloud(book()), "limit": 1, "total": 2}
    result = consume(Catalog(data), limit=1)
    assert result["next_page"]["arguments"]["revision"] == 8
    assert result["next_page"]["arguments"]["origin"] == "google"


def witness(quote, **extra):
    return {"source_id": "manual", "sha256": SHA, "locator": "chapter 1", "quote": quote, **extra}


def test_relation_witness_preserves_native_title_url_and_distinct_quotations():
    first = witness("A stable definition.", source_url="https://example.org/paper", source_title="Study")
    second = witness("This is another statement in the same paragraph.")
    duplicate = witness("A stable definition.")
    row = {**book(), "content_key": "topic/model/relation/a/uses/b", "category": "relation",
           "value": [{"id": "a"}, "uses", {"id": "b"}, {}, [duplicate, first, second]]}
    record = consume(Catalog(cloud(row)))["records"][0]
    assert record["source_reference_count"] == 2 and record["next_reference_offset"] is None
    refs = record["source_references"]
    assert (refs[0]["url"], refs[0]["source_title"]) == ("https://example.org/paper", "Study")
    assert [r["quote"] for r in refs] == [first["quote"], second["quote"]]
    assert all(r["quote_sha256"] == hashlib.sha256(r["quote"].encode()).hexdigest() for r in refs)


def test_quote_preview_is_bounded_and_digest_identifies_full_unicode_quote():
    common = "Línea 😀 " * 57
    a = witness(common + "one ending")
    b = witness(common + "the other ending")
    row = {**book(), "content_key": "topic/model/concept/x", "category": "concept",
           "value": [{"id": "x"}, [[{}, {}, a], [{}, {}, b]]]}
    refs = consume(Catalog(cloud(row)))["records"][0]["source_references"]
    assert len(refs) == 2 and refs[0]["quote"] == refs[1]["quote"] == common[:400]
    assert refs[0]["quote_sha256"] != refs[1]["quote_sha256"]
    assert refs[0]["quote_truncated"] and refs[0]["quote_length"] == len(a["quote"])
    assert refs[0]["quote_sha256"] == hashlib.sha256(a["quote"].encode("utf8")).hexdigest()


def test_cross_domain_glossary_witness_rejected_before_return():
    row = {**book(), "category": "glossary", "content_key": "record/glossary/term",
           "value": [{"domain_id": "alpha", "kind": "glossary", "id": "term"},
                     [{"witnesses": [witness("Foreign quote", domain_id="beta")]}]]}
    with pytest.raises(ValueError, match="another editorial domain"):
        consume(Catalog(cloud(row)))


def test_cloud_full_reference_route_is_one_pinned_key_in_same_approval_state():
    pins = [witness(f"Passage {i}.", source_id=f"source-{i}") for i in range(15)]
    key = "topic/model/analysis"
    row = {**book(), "category": "analysis", "content_key": key, "value": [{}, pins, [], []]}
    record = consume(Catalog(cloud(row)), status="all")["records"][0]
    assert len(record["source_references"]) == 12 and record["source_reference_count"] == 15
    assert record["next_reference_offset"] == 12
    assert record["full_reference_source"] == {"tool": "read_google_domain_content", "server": "catalog-domains",
        "arguments": dict(domain_id="alpha", expected_revision=8, content_key=key, status="approved",
                          kind="all", include_values=True, offset=0, limit=1)}


def test_workspace_full_reference_route_keeps_filter_and_absolute_row_offset():
    args = dict(domain_id="alpha", expected_revision=11, status="all", kind="analysis", offset=10, limit=2)
    rows = [dict(key="topic/first/analysis", category="analysis", status="pending", label="First", evidence=[]),
            dict(key="topic/second/analysis", category="analysis", status="approved", label="Second",
                 evidence=[witness(str(i)) for i in range(15)])]
    async def upstream(name, arguments):
        if name == "list_domains":
            return {"domains": [ALPHA]}
        assert name == "review_domain_content" and arguments == args
        return {**{k: args[k] for k in ("domain_id", "offset", "limit")}, "revision": 11, "rows": rows, "total": 12}
    result = consume(upstream, origin="workspace", limit=2, offset=10, kind="analysis", status="all")
    record = result["records"][1]
    assert record["source_reference_count"] == 15
    assert record["full_reference_source"]["arguments"] == {**args, "offset": 11, "limit": 1}
    assert result["records"][0]["reference_note"] == "No direct source reference is recorded for this version."


def test_workspace_manually_registered_endpoint_on_an_evaluation_is_preserved():
    item = dict(id="audit", kind="evaluation", domain_id="alpha",
                reference="https://example.org/reports/9", access="Request the research viewer role.")
    row = dict(status="approved", key="record/evaluation/audit", category="evaluation", label="Audit",
               content_sha256=digest(item), evidence=[])
    record = consume(Catalog(RuntimeError(MISSING), [row], item))["records"][0]
    assert record["source_references"][0] == {
        "reference": item["reference"], "access_instructions": item["access"]}
    changed = {**item, "reference": "https://different.example/"}
    assert consume(Catalog(RuntimeError(MISSING), [row], changed))["records"][0]["source_references"] == []
