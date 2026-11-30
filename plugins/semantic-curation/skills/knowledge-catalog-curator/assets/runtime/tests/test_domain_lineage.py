"""Replay multi-project Data Lineage responses at the Google REST boundary."""

from contextlib import nullcontext

import pytest
from test_domain_data_scans import ENTRY, HOME
from test_domain_google_import import PROJECT, REGION, Reply

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_lineage import read_google_lineage
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.lineage_gcp import API_ROOT

pytest_plugins = ["test_domain_data_scans", "test_google_domain_content"]


def link(source, target):
    return {"source": {"fullyQualifiedName": source}, "target": {"fullyQualifiedName": target},
            "name": "projects/secret-project/locations/eu/links/secret-link"}


class GoogleReads:
    def __init__(self, *pages, cloud=None):
        self.pages, self.cloud, self.calls = list(pages), cloud, []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if url.startswith(API_ROOT):
            assert method == "POST" and url.endswith(":searchLinks")
            page = self.pages.pop(0)
            return page if isinstance(page, Reply) else Reply(page)
        assert method == "GET" and "/data?" not in url
        return self.cloud.request(method, url, **kwargs)


@pytest.fixture
def synchronized(sources, monkeypatch):
    store, identities, members = sources
    monkeypatch.setattr(domain_provider, "domain_context", lambda binding, **kw: {"uid": identities[binding]})
    for name in ("sales", "support"):
        members[HOME + name].append({"id": "gcp-peer", "kind": "source", "title": "Staging",
                                     "reference": ENTRY + f"data-sources/datasets/{name}/tables/stage.1"})
        store.domain_action(name, "sync", 2)
    return store, identities, members


def test_mcp_upstream_membership_and_opaque_pagination(synchronized, monkeypatch):
    store, _, members = synchronized
    sales = "bigquery:data-sources.sales."
    sibling = "bigquery:data-sources.support.orders"
    anchor, peer = sales + "orders", sales + "`stage.1`"
    raw = "secret-project-cursor"
    remote = GoogleReads({"links": [link(sibling, anchor), link(sales + "unregistered", anchor)],
                          "nextPageToken": raw}, {"links": [link(peer, anchor)]})
    monkeypatch.setattr(domain_provider, "google_session", lambda project: nullcontext(remote))
    read = domain_tools(store)["read_google_lineage"]
    first = read("sales", 3, source_id="gcp-same-id", limit=2)
    assert first["links"] == [] and first["omitted_links"] == 2 and first["next_page_token"]
    assert all(word not in str(first) for word in (sibling, "unregistered", "secret"))
    token = first["next_page_token"]
    for args in ({"domain_id": "support"}, {"direction": "downstream"}, {"limit": 1}, {"source_id": "gcp-peer"}):
        choice = {"domain_id": "sales", "source_id": "gcp-same-id", "limit": 2, **args}
        with pytest.raises(ValueError, match="token"):
            read(expected_revision=3, page_token=token, **choice)
    assert len(remote.calls) == 1
    second = read("sales", 3, "gcp-same-id", limit=2, page_token=token)
    assert second["links"] == [{"source": peer, "target": anchor}] and second["omitted_links"] == 0
    assert second["origin"] == "google_data_lineage_rest" and second["observation"] == "live"
    assert second["revision"] == 3 and second["source_fqn"] == anchor and second["next_page_token"] is None
    assert all(url == API_ROOT + "projects/data-sources/locations/eu:searchLinks" for _, url, _ in remote.calls)
    assert [kw["json"] for _, _, kw in remote.calls] == [
        {"target": {"fullyQualifiedName": anchor}, "pageSize": 2, "pageToken": t} for t in ("", raw)]
    members[HOME + "sales"].clear()
    with pytest.raises(ValueError, match="does not include"):
        read("sales", 3, "gcp-same-id", limit=2, page_token=token)
    assert len(remote.calls) == 2


def test_downstream_rechecks_live_assignments_and_domain_identity(synchronized):
    store, identities, members = synchronized
    anchor = "bigquery:data-sources.support.orders"
    peer = "bigquery:data-sources.support.`stage.1`"
    remote = GoogleReads({"links": [link(anchor, peer), link(peer, anchor), {"source": []}]})
    members[HOME + "support"].pop()  # Still in the synchronized local revision, removed in Google.
    page = read_google_lineage(store, "support", 3, source_id="gcp-same-id", direction="downstream", session=remote)
    assert page["links"] == [] and page["omitted_links"] == 3
    assert "secret" not in str(page) and peer not in str(page)
    assert remote.calls[0][2]["json"]["source"] == {"fullyQualifiedName": anchor}
    identities[HOME + "support"] = "new-uid"
    with pytest.raises(ValueError, match="identity"):
        read_google_lineage(store, "support", 3, source_id="gcp-same-id", session=remote)
    assert len(remote.calls) == 1


@pytest.mark.parametrize("change", ["uid", "revision", "remove-peer"])
def test_domain_change_while_google_is_searching(synchronized, change):
    store, identities, members = synchronized
    anchor, peer = "bigquery:data-sources.sales.orders", "bigquery:data-sources.sales.`stage.1`"

    class ChangeDuringRead(GoogleReads):
        def request(self, method, url, **kwargs):
            if change == "revision":
                store.domain_action("sales", "add", 3, {"kind": "glossary", "id": "k", "title": "Changed"})
            elif change == "uid":
                identities[HOME + "sales"] = "recreated"
            else:
                members[HOME + "sales"].pop()
            return super().request(method, url, **kwargs)

    remote = ChangeDuringRead({"links": [link(peer, anchor)]})
    if change == "remove-peer":
        page = read_google_lineage(store, "sales", 3, source_id="gcp-same-id", session=remote)
        assert not page["links"] and page["omitted_links"] == 1 and peer not in str(page)
    else:
        with pytest.raises(ValueError):
            read_google_lineage(store, "sales", 3, source_id="gcp-same-id", session=remote)
    assert len(remote.calls) == 1


def test_upstream_rejects_repeated_google_cursor_before_releasing_rows(synchronized):
    store, _, _ = synchronized
    remote = GoogleReads({"nextPageToken": "loop"}, {"nextPageToken": "loop"})
    first = read_google_lineage(store, "sales", 3, source_id="gcp-same-id", session=remote)
    with pytest.raises(CatalogError, match="inconsistent"):
        read_google_lineage(store, "sales", 3, source_id="gcp-same-id", page_token=first["next_page_token"], session=remote)


def test_verified_publication_exposes_only_its_own_receipted_tables(catalog):
    store, cloud, receipts = catalog
    ds = {k: r["resource"].rsplit("/", 1)[1] for k, r in receipts.items()}
    base = f"bigquery:{PROJECT}.{ds['alpha']}."
    anchor, documents = base + "editorial_content_v1", base + "documents"
    foreign = f"bigquery:{PROJECT}.{ds['beta']}.documents"
    remote = GoogleReads({"links": [link(anchor, documents), link(anchor, foreign), link(anchor, base + "undeclared")]},
                         cloud=cloud)
    result = read_google_lineage(store, "alpha", 7, direction="downstream", session=remote)
    assert result["links"] == [{"source": anchor, "target": documents}] and result["omitted_links"] == 2
    assert result["lineage_project"] == PROJECT and result["lineage_location"] == REGION
    assert result["target_kind"] == "editorial_snapshot_table" and result["revision"] == 7
    assert "secret" not in str(result) and ds["beta"] not in str(result) and "undeclared" not in str(result)
    assert ds["beta"] not in str(remote.calls) and "undeclared" not in str(remote.calls)
    assert any(url.endswith("/tables/documents") for _, url, _ in remote.calls)
    cloud.tables[(ds["alpha"], "documents")][0]["tableReference"]["datasetId"] = ds["beta"]
    remote = GoogleReads({"links": [link(documents, anchor)]}, cloud=cloud)
    bad = read_google_lineage(store, "alpha", 7, session=remote)
    assert bad["links"] == [] and bad["omitted_links"] == 1 and ds["beta"] not in str(bad)
    with pytest.raises(ValueError, match="No Google approval snapshot"):
        read_google_lineage(store, "alpha", 99, session=GoogleReads())
    cloud.datasets[ds["alpha"]]["labels"]["kc_domain"] = "beta"
    with pytest.raises(CatalogError, match="identity does not match"):
        read_google_lineage(store, "alpha", 7, session=GoogleReads(cloud=cloud))


@pytest.mark.parametrize("status,reason,service,expected", [
    (403, "SERVICE_DISABLED", "datalineage.googleapis.com", "SERVICE_DISABLED"),
    (403, "IAM_PERMISSION_DENIED", "datalineage.googleapis.com", "403: read failed"),
    (403, "SERVICE_DISABLED", "elsewhere.googleapis.com", "403: read failed"),
    (500, "SERVICE_DISABLED", "datalineage.googleapis.com", "500: read failed")])
def test_service_disabled_is_distinct_from_empty_and_iam_denied(synchronized, status, reason, service, expected):
    error = {"error": {"message": "secret-project error", "details": [{
        "@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason,
        "metadata": {"service": service, "consumer": "projects/123456789"}}]}}
    with pytest.raises(CatalogError, match=expected) as raised:
        read_google_lineage(synchronized[0], "sales", 3, source_id="gcp-same-id", session=GoogleReads(Reply(error, status)))
    assert "secret-project" not in str(raised.value)
    if expected == "SERVICE_DISABLED":
        assert "data-sources" in str(raised.value) and "projects/123456789" in str(raised.value)


@pytest.mark.parametrize("options", [{"expected_revision": 2}, {"limit": True}, {"page_token": 20},
                                     {"direction": "all"}, {"limit": 101}, {"page_token": "invalid"}])
def test_rejects_invalid_or_stale_selection_before_lineage_search(synchronized, options):
    remote = GoogleReads()
    with pytest.raises(ValueError):
        read_google_lineage(synchronized[0], "sales", source_id="gcp-same-id", session=remote,
                            **{"expected_revision": 3, **options})
    assert not remote.calls
