"""Dataplex reads are limited to one bound source or one verified publication table."""

import json

import pytest
from test_domain_provider import Queue

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_scans import read_google_data_scans
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError

HOME = "projects/catalog-project/locations/us-central1/dataDomains/"
COLLECTION = "projects/scan-project/locations/us-east1/dataScans"
ENTRY = "projects/123456789/locations/eu/entryGroups/@bigquery/entries/bigquery.googleapis.com/projects/"


@pytest.fixture
def sources(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.sqlite3")
    identities = {HOME + d: d + "-uid" for d in ["sales", "support"]}
    monkeypatch.setattr(domain_provider, "domain_context", lambda binding: {"uid": identities[binding]})
    members = {}
    monkeypatch.setattr(domain_provider, "discover", lambda binding, **kw: members[binding])
    for domain in ("sales", "support"):
        binding = HOME + domain
        reference = ENTRY + f"data-sources/datasets/{domain}/tables/orders"
        members[binding] = [{"kind": "source", "id": "gcp-same-id", "reference": reference, "title": "Orders"}]
        store.request_domain(domain, domain.title(), binding=binding)
        store.domain_action(domain, "sync", 1)
    return store, identities, members


def scan(domain="sales", **extra):
    target = f"//bigquery.googleapis.com/projects/data-sources/datasets/{domain}/tables/orders"
    return {"name": COLLECTION + "/quality", "uid": "scan-uid", "data": {"resource": target},
            "type": "DATA_QUALITY", "state": "ACTIVE", **extra}


def lookup(store, session, domain="sales", **extra):
    return read_google_data_scans(store, domain, 2, source_id="gcp-same-id", scan_project="scan-project",
                                  scan_location="us-east1", session=session, **extra)


def test_scoped_listing_rechecks_source_and_pins_owning_scan_collection(sources):
    store, identities, members = sources
    for domain in ("sales", "support"):
        data = scan(domain)
        transport = Queue({"dataScans": [data], "nextPageToken": "second"}, {})
        page = lookup(store, transport, domain, limit=1)
        assert page["source_resource"] == data["data"]["resource"]
        assert page["next_page_token"] == "second" and page["scans"][0]["scan_id"] == "quality"
        assert page["target_kind"] == "synchronized_source" and page["origin"] == "google_dataplex_rest"
        query = transport.calls[0][2]["params"]
        assert query["filter"] == "data.resource=" + json.dumps(page["source_resource"]) and query["pageSize"] == 1
        last = lookup(store, transport, domain, limit=1, page_token="second")
        assert last["scans"] == [] and last["next_page_token"] is None
        assert all(m == "GET" and path == COLLECTION for m, path, _ in transport.calls)
    transport = Queue()
    identities[HOME + "support"] = "replacement"
    with pytest.raises(ValueError, match="identity"):
        lookup(store, transport, "support")
    members[HOME + "sales"].clear()
    with pytest.raises(ValueError, match="does not include"):
        lookup(store, transport)
    assert transport.calls == []


def test_scan_details_project_only_aggregate_results_of_verified_scan(sources):
    store, _, _ = sources
    header = scan()
    result = scan(executionStatus={"latestJobEndTime": "2026-11-29T12:00:00Z"},
                  dataQualityResult={"passed": False, "score": 83.0, "rowCount": "42", "rules": ["private rule"]},
                  labels={"neighbor": "other domain"})
    remote = Queue(header, result)
    full = lookup(store, remote, scan_id="quality")["scans"][0]
    assert full["dataQualityResult"] == {"passed": False, "score": 83.0, "rowCount": "42"}
    assert full["executionStatus"]["latestJobEndTime"] == "2026-11-29T12:00:00Z"
    assert "private" not in str(full) and "other domain" not in str(full)
    assert [kw["params"]["view"] for _, _, kw in remote.calls] == ["BASIC", "FULL"]
    remote = Queue(scan("support"))
    with pytest.raises(CatalogError, match="selected domain"):
        lookup(store, remote, scan_id="quality")
    assert len(remote.calls) == 1
    with pytest.raises(CatalogError, match="identity changed"):
        lookup(store, Queue(header, scan(uid="recreated")), scan_id="quality")
    with pytest.raises(CatalogError, match="selected domain"):
        lookup(store, Queue(header, scan("support")), scan_id="quality")


@pytest.mark.parametrize("page", [
    {"dataScans": [scan("support")]}, {"dataScans": [scan(name="projects/scan-project/locations/us-west1/dataScans/quality")]},
    {"dataScans": [scan(uid=None)]}, {"unreachable": ["region"]}, {"nextPageToken": "same"},
    {"dataScans": "not a page"}, {"dataScans": [scan(), scan()]}, {"dataScans": [scan(executionStatus="invalid")]},
])
def test_mismatched_or_incomplete_scans_cannot_be_reported(sources, page):
    with pytest.raises(CatalogError):
        lookup(sources[0], Queue(page), page_token="same")


def test_scoped_list_does_not_assume_a_project_number(sources):
    listed = scan(name=COLLECTION.replace("scan-project", "999999999") + "/quality")
    good = {"projectId": "scan-project", "projectNumber": "999999999"}
    remote = Queue({"dataScans": [listed]}, good)
    assert lookup(sources[0], remote)["scans"][0]["uid"] == "scan-uid"
    bad = {**good, "projectNumber": "888888888"}
    with pytest.raises(CatalogError, match="scan project"):
        lookup(sources[0], Queue({"dataScans": [listed]}, bad))


@pytest.mark.parametrize("args", [{"scan_id": "../foreign"}, {"limit": 0}, {"page_token": 9},
                                  {"scan_id": "quality", "page_token": "later"}])
def test_invalid_scan_identifiers_fail_before_access(sources, args):
    remote = Queue()
    with pytest.raises(ValueError):
        lookup(sources[0], remote, **args)
    assert remote.calls == []
