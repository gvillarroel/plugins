"""An explicit source binds each managed Google resource to an editorial domain."""

import asyncio
from contextlib import nullcontext

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from test_domain_provider import Queue

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_managed_resources import read_managed
from knowledge_catalog.domain_server import make_mcp
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError


def resource(project="sales-project", kind="glossaries"):
    return f"projects/{project}/locations/us-central1/{kind}/dictionary"


def header(name, **fields):
    return {"name": name, "uid": "google-" + name.split("/")[-1], "description": "Definition", **fields}


@pytest.fixture
def store(tmp_path):
    workspace = DomainStore(tmp_path / "domains.sqlite3")
    for scope in ("sales", "operations"):
        workspace.request_domain(scope, scope.title())
        for revision, kind, ref in [(1, "glossary", "//dataplex.googleapis.com/" + resource(scope + "-project")),
                                    (2, "product", "https://dataplex.googleapis.com/v1/" + resource(scope + "-project", "dataProducts"))]:
            workspace.domain_action(scope, "add", revision,
                                    {"kind": "source", "id": kind, "title": "Dictionary", "reference": ref})
        workspace.domain_action(scope, "add", 3, {"kind": "glossary", "id": "own-definition", "title": "Local word"})
    return workspace


def read(store, replies, view="glossary", *, scope="sales", source="glossary", **args):
    collection = "dataProducts" if source == "product" else "glossaries"
    return read_managed(store, scope, 4, source, collection, view, session=replies, **args)


def test_same_source_id_resolves_only_its_registered_project_and_local_definitions_are_distinct(store):
    for domain in ("sales", "operations"):
        ref = resource(domain + "-project")
        api = Queue(header(ref, termCount=0, categoryCount=2, labels={"foreign": "data"}))
        result = read(store, api, scope=domain)
        assert result["source_reference"] == "//dataplex.googleapis.com/" + ref and result["source_id"] == "glossary"
        assert result["domain_id"] == domain and result["revision"] == 4
        assert result["resource_kind"] == "google_managed_glossary" and result["source_assignment"] == "editorial_source"
        assert result["approval_semantics"] == "live_google_metadata" and result["resource"]["termCount"] == 0
        assert "labels" not in result["resource"] and [call[:2] for call in api.calls] == [("GET", ref)]
    api = Queue()
    with pytest.raises(ValueError, match="source registered"):
        read(store, api, source="own-definition")
    with pytest.raises(ValueError, match="revision changed"):
        read_managed(store, "sales", 1, "glossary", "glossaries", "glossary", session=api)
    assert api.calls == []


def test_native_glossary_terms_and_hierarchy_remain_inside_parent_and_pagination_pins_uid(store):
    ref = resource()
    parent = header(ref)
    term = header(ref + "/terms/stock", parent=ref + "/categories/inventory", description="Quantity on hand")
    category = header(ref + "/categories/inventory", parent=ref)
    api = Queue(parent, {"terms": [term], "nextPageToken": "two"}, parent)
    response = read(store, api, view="terms", limit=1)
    assert response["items"] == [{**term, "id": "stock"}] and response["next_page_token"] == "two"
    assert response["next_page"] == {"tool": "read_google_glossary", "arguments": {"domain_id": "sales",
        "source_id": "glossary", "expected_revision": 4, "expected_uid": parent["uid"], "view": "terms",
        "limit": 1, "page_token": "two"}}
    assert api.calls[1][1] == ref + "/terms" and api.calls[1][2]["params"]["pageSize"] == 1
    with pytest.raises(ValueError, match="UID"):
        read(store, Queue(), view="terms", page_token="two")
    api = Queue(parent, {}, parent)
    response = read(store, api, view="terms", page_token="two", expected_uid=parent["uid"])
    assert response["items"] == [] and response["next_page_token"] is None and api.calls[1][2]["params"]["pageToken"] == "two"
    api = Queue(parent, category, parent)
    response = read(store, api, view="categories", item_id="inventory")
    assert response["items"][0]["parent"] == ref and api.calls[1][1] == ref + "/categories/inventory"
    with pytest.raises(CatalogError, match="UID"):
        read(store, Queue(parent), view="terms", page_token="two", expected_uid="recreated")
    with pytest.raises(CatalogError, match="changed identity"):
        read(store, Queue(parent, {"categories": [category]}, {**parent, "uid": "recreated"}), view="categories")


def test_product_assets_are_scoped_registered_links_and_do_not_expose_contacts_or_access_groups(store):
    ref = resource(kind="dataProducts")
    parent = header(ref, assetCount=1, accessGroups={"secret": "data"}, ownerEmails=["person@example.test"])
    uri = "//bigquery.googleapis.com/projects/data-project/datasets/sales/tables/orders"
    asset = header(ref + "/dataAssets/table", resource=uri, accessGroupConfigs={"secret": "config"})
    api = Queue(parent, {"dataAssets": [asset]}, parent)
    page = read(store, api, source="product", view="assets")
    assert page["resource_kind"] == "google_data_product" and page["resource"]["assetCount"] == 1
    assert page["items"][0]["resource"] == uri and "secret" not in str(page) and "ownerEmails" not in str(page)
    assert [call[1] for call in api.calls] == [ref, ref + "/dataAssets", ref]
    assert api.calls[1][2]["params"]["fields"] == "dataAssets(name,uid,updateTime,resource),nextPageToken"
    read(store, Queue(parent, asset, parent), source="product", view="assets", item_id="table")
    with pytest.raises(CatalogError, match="outside"):
        read(store, Queue(parent, {**asset, "name": ref + "/dataAssets/different"}), source="product", view="assets", item_id="table")


@pytest.mark.parametrize("page", [
    {"terms": [header(resource("operations-project") + "/terms/item", parent=resource())]},
    {"terms": [header(resource() + "/terms/item", parent=resource("operations-project"))]},
    {"terms": [header(resource() + "/terms/item", parent=resource() + "/terms/another")]},
    {"terms": [header(resource() + "/terms/item", parent=resource(), uid="")]},
    {"unreachableLocations": ["zone"]}, {"nextPageToken": "continues"},
])
def test_out_of_scope_or_incomplete_google_metadata_never_becomes_a_result(store, page):
    with pytest.raises(CatalogError):
        read(store, Queue(header(resource()), page), view="terms", expected_uid="google-dictionary", page_token="continues")


def test_numeric_project_alias_requires_the_google_project_identity(store):
    canonical = resource("555555555")
    api = Queue(header(canonical), {"projectNumber": "555555555", "projectId": "sales-project"})
    assert read(store, api)["resource"]["name"] == canonical
    with pytest.raises(CatalogError, match="different project"):
        read(store, Queue(header(canonical), {"projectNumber": "444444444", "projectId": "sales-project"}))
    term = header(canonical + "/terms/sale", parent=canonical)
    api = Queue(header(resource()), {"terms": [term]}, {"projectNumber": "555555555", "projectId": "sales-project"},
                header(resource()))
    assert read(store, api, view="terms")["items"][0]["name"] == term["name"]


@pytest.mark.parametrize("ref", [resource() + "/terms/one", "https://neighbor.example/" + resource(),
    "https://dataplex.googleapis.com/v1/" + resource() + "?view=all", resource(kind="dataProducts"),
    "//dataplex.googleapis.com/projects/sales-project/locations/us-central1/glossaries/../other"])
def test_a_term_url_another_collection_or_external_link_cannot_grant_access_to_a_glossary(store, ref):
    store.domain_action("sales", "edit", 4, {"kind": "source", "id": "glossary", "reference": ref})
    api = Queue()
    with pytest.raises(ValueError, match="directly"):
        read_managed(store, "sales", 5, "glossary", "glossaries", "terms", session=api)
    assert api.calls == []


def test_synchronized_dataplex_entries_recheck_membership_then_use_the_exact_native_resource(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.sqlite3")
    binding = "projects/owner-project/locations/us-central1/dataDomains/accounting"
    ref = resource("source-project")
    entry = "projects/source-project/locations/us-central1/entryGroups/@dataplex/entries/" + ref
    hits = [{"kind": "source", "id": "gcp-one", "title": "Dictionary", "reference": entry}]
    monkeypatch.setattr(domain_provider, "domain_context", lambda b: {"uid": "bound-domain"})
    monkeypatch.setattr(domain_provider, "discover", lambda b, **kw: hits)
    store.request_domain("accounting", "Accounting", binding=binding)
    store.domain_action("accounting", "sync", 1)
    api = Queue(header(ref))
    result = read_managed(store, "accounting", 2, "gcp-one", "glossaries", "glossary", session=api)
    assert result["source_assignment"] == "native_domain_entry" and api.calls[0][1] == ref
    hits.clear()
    api = Queue()
    with pytest.raises(ValueError, match="does not include"):
        read_managed(store, "accounting", 2, "gcp-one", "glossaries", "glossary", session=api)
    assert api.calls == []


def test_authenticated_google_errors_do_not_look_like_an_empty_glossary(store):
    with pytest.raises(CatalogError, match="HTTP 403"):
        read(store, Queue(403))
    with pytest.raises(CatalogError, match="linked Google resource was not found"):
        read(store, Queue(404))


def test_source_reassigned_during_remote_read_requires_a_fresh_revision(store):
    class Changing(Queue):
        def request(self, *args, **kwargs):
            store.domain_action("sales", "edit", 4, {"kind": "source", "id": "glossary",
                                                     "reference": "//dataplex.googleapis.com/" + resource("new-project")})
            return super().request(*args, **kwargs)
    with pytest.raises(ValueError, match="revision changed"):
        read(store, Changing(header(resource())))


def test_tool_round_trip_includes_a_callable_page_in_the_pinned_workspace(store, monkeypatch):
    ref = resource()
    parent = header(ref)
    term = header(ref + "/terms/first", parent=ref)
    api = Queue(parent, {"terms": [term], "nextPageToken": "continue"}, parent, parent, {}, parent)
    monkeypatch.setattr(domain_provider, "google_session", lambda project: nullcontext(api))

    async def run():
        async with create_connected_server_and_client_session(make_mcp(store)) as client:
            first = await client.call_tool("read_google_glossary", {"domain_id": "sales", "expected_revision": 4,
                                                    "source_id": "glossary", "view": "terms", "limit": 1})
            assert not first.isError
            page = first.structuredContent
            assert page["items"][0]["id"] == "first" and page["resource_kind"] == "google_managed_glossary"
            continuation = page["next_page"]
            last = await client.call_tool(continuation["tool"], continuation["arguments"])
            assert not last.isError and last.structuredContent["items"] == [] and not last.structuredContent["next_page_token"]
    asyncio.run(run())
