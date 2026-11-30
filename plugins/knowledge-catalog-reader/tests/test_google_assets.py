from copy import deepcopy
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from test_google_content import run, snapshot
from google_api import GoogleAPIError
from google_assets import list_assets
from google_directory import BIGQUERY


def row(s, table, **fields):
    return {"tableReference": {"projectId": s["project"], "datasetId": s["dataset"], "tableId": table},
            "type": "TABLE", **fields}


class Tables:
    def __init__(self, s, *pages):
        self.url = f"{BIGQUERY}/projects/{s['project']}/datasets/{s['dataset']}"
        self.dataset = {"datasetReference": {"projectId": s["project"], "datasetId": s["dataset"]},
                        "location": s["location"].upper(),
                        "labels": {"kc_domain": s["id"], "kc_snapshot": s["snapshot"], "kc_editorial": "v1"}}
        self.pages = dict(zip(["", "second", "third"], pages))
        self.calls = []

    async def get(self, url, *, params):
        self.calls.append((url, params))
        if url == self.url:
            assert params == {"datasetView": "METADATA", "fields": "datasetReference,location,labels"}
            return self.dataset
        assert url == self.url + "/tables"
        assert params["maxResults"] > 0 and "tableReference" in params["fields"]
        page = self.pages[params.get("pageToken", "")]
        if isinstance(page, Exception):
            raise page
        return page


def test_list_tables_over_native_pages_with_revision_scope_dates_and_additional_unicode_name():
    s = snapshot(rev=3, formal=True, index=False)
    accent = "Résumé 2026–méthodes"
    source = Tables(s,
                    {"tables": [row(s, "ontologies"), row(s, "items")], "nextPageToken": "second", "totalItems": 7},
                    {"tables": [row(s, accent, type="VIEW", creationTime="1700000000000", expirationTime="1800000000000"),
                                row(s, "glossary_support_v1")], "nextPageToken": "third", "totalItems": 7},
                    {"tables": [row(s, "editorial_history_v1"), row(s, "documents"), row(s, "editorial_content_v1")],
                     "totalItems": 7})
    first = run(list_assets(source, s, limit=3, offset=0))
    assert first["origin"] == "google_bigquery_metadata"
    assert (first["scope_mode"], first["assignment_uid"], first["binding"], first["revision"]) == (
        "data_domain", s["assignment_uid"], s["binding"], 3)
    assert first["dataset"] == f"//bigquery.googleapis.com/projects/{s['project']}/datasets/{s['dataset']}"
    assert (first["total"], first["offset"], first["limit"], first["next_offset"]) == (7, 0, 3, 3)
    assert [p.get("pageToken") for _, p in source.calls] == [None, None, "second", "third"]
    second = run(list_assets(source, s, limit=4, offset=first["next_offset"]))
    assert second["next_offset"] is None
    rows = first["assets"] + second["assets"]
    assert [r["table_id"] for r in rows] == sorted([accent, "documents", "editorial_content_v1", "editorial_history_v1",
                                                     "glossary_support_v1", "items", "ontologies"])
    assert run(list_assets(source, s, offset=70))["assets"] == []
    by_id = {r["table_id"]: r for r in rows}
    assert {k for k, r in by_id.items() if r["approval_semantics"] == "content_status"} == {"editorial_content_v1"}
    assert by_id["editorial_history_v1"]["approval_semantics"] == "decision_history"
    assert {k: r["classification"] for k, r in by_id.items()} == {
        accent: "additional", "documents": "document_versions", "editorial_content_v1": "editorial_content",
        "editorial_history_v1": "editorial_history", "glossary_support_v1": "glossary_support", "items": "inventory_items",
        "ontologies": "source_ontologies"}
    item = by_id[accent]
    assert item["table_type"] == "VIEW" and item["approval_semantics"] == "not_asserted"
    assert item["creation_time_ms"] == 1700000000000 and item["expiration_time_ms"] == 1800000000000
    assert "expiration_time_ms" not in by_id["documents"]
    assert item["table_reference"] == row(s, accent)["tableReference"]
    endpoint = urlsplit(item["metadata_endpoint"])
    assert endpoint.netloc == "bigquery.googleapis.com" and endpoint.query == ""
    assert unquote(endpoint.path) == f"/bigquery/v2/projects/{s['project']}/datasets/{s['dataset']}/tables/{accent}"
    assert item["resource"] == "//bigquery.googleapis.com/" + endpoint.path.split("/v2/")[1]
    assert parse_qs(urlsplit(item["console_url"]).query) == {
        "project": [s["project"]], "p": [s["project"]], "d": [s["dataset"]], "t": [accent], "page": ["table"]}


def test_real_table_types_and_verified_project_number_are_preserved():
    s = snapshot()
    rows = [row(s, "editorial_content_v1", type="EXTERNAL"), row(s, "published_ontology_v1"), row(s, "abc", type="SNAPSHOT")]
    rows[0]["tableReference"]["projectId"] = s["project_number"]
    source = Tables(s, {"tables": rows})
    source.dataset["datasetReference"]["projectId"] = s["project_number"]
    result = run(list_assets(source, s))
    by_id = {r["table_id"]: r for r in result["assets"]}
    assert result["entry_group_uid"] == s["entry_group_uid"]
    assert by_id["editorial_content_v1"]["classification"] == "additional"
    assert by_id["editorial_content_v1"]["approval_semantics"] == "not_asserted"
    assert by_id["editorial_content_v1"]["table_reference"]["projectId"] == s["project_number"]
    assert by_id["published_ontology_v1"]["classification"] == "published_ontology"
    assert by_id["abc"]["table_type"] == "SNAPSHOT"


def test_same_domain_dataset_and_revision_in_different_projects():
    a = snapshot()
    b = {**a, "project": "other-catalog", "project_number": "987654321", "location": "europe-west1",
         "entry_group": a["entry_group"].replace("my-catalog", "other-catalog").replace("us-central1", "europe-west1")}
    for home in (a, b):
        source = Tables(home, {"tables": [row(home, "items")]})
        result = run(list_assets(source, home))
        item = result["assets"][0]
        assert item["table_reference"]["projectId"] == home["project"] and result["location"] == home["location"]
        assert item["resource"].startswith(result["dataset"] + "/tables/")
    mismatch = Tables(a, {"tables": [row(b, "items")]})
    with pytest.raises(ValueError, match="outside the selected"):
        run(list_assets(mismatch, a))


@pytest.mark.parametrize("field,value", [
    (("labels", "kc_snapshot"), "prefix"), (("labels", "kc_domain"), "other"),
    (("labels", "kc_editorial"), "other"), (("datasetReference", "projectId"), "another-project"),
    (("datasetReference", "datasetId"), "another_dataset"), (("location",), "europe-west1"), (("location",), None)])
def test_get_verifies_google_metadata_before_listing(field, value):
    s = snapshot()
    source = Tables(s)
    native = source.dataset[field[0]] if len(field) == 2 else source.dataset
    # A collision on the first 12 characters would otherwise allow the same dataset ID.
    native[field[-1]] = s["snapshot"][:12] + "b" * 12 if value == "prefix" else value
    with pytest.raises(ValueError, match="metadata does not match"):
        run(list_assets(source, s))
    assert [url for url, _ in source.calls] == [source.url]


def test_invalid_domain_binding_rejected_before_google_call():
    s = snapshot(formal=True, index=False)
    src = Tables(s)
    s["assignment"] += "-other"
    with pytest.raises(ValueError, match="assignment"):
        run(list_assets(src, s))
    assert src.calls == []


def test_empty_dataset_is_distinct_from_metadata_permission_denial():
    s = snapshot()
    assert run(list_assets(Tables(s, {"totalItems": 0}), s))["total"] == 0
    forbidden = GoogleAPIError("bigquery.googleapis.com", 403, "accessDenied", "Missing bigquery.tables.list")
    with pytest.raises(GoogleAPIError) as exc:
        run(list_assets(Tables(s, forbidden), s))
    assert exc.value is forbidden


@pytest.mark.parametrize("problem", ["duplicate", "loop", "short", "total_changed", "wrong_dataset", "invalid_name"])
def test_inconsistent_inventory_fails_even_if_problem_is_on_an_unrequested_page(problem):
    s = snapshot()
    first = {"tables": [row(s, "documents")], "nextPageToken": "second", "totalItems": 2}
    second = {"tables": [row(s, "items")], "totalItems": 2}
    if problem == "duplicate":
        second["tables"] = deepcopy(first["tables"])
    elif problem == "loop":
        second["nextPageToken"] = "second"
    elif problem == "short":
        second["tables"] = []
    elif problem == "total_changed":
        second["totalItems"] = 4
    elif problem == "wrong_dataset":
        second["tables"][0]["tableReference"]["datasetId"] = snapshot(rev=8)["dataset"]
    else:
        second["tables"][0]["tableReference"]["tableId"] = "../items"
    with pytest.raises(ValueError):
        run(list_assets(Tables(s, first, second), s, limit=1))


@pytest.mark.parametrize("limit,offset", [(True, 0), (0, 0), (101, 0), (1, -1), (1, True), (1, 2**63 - 1)])
def test_rejects_out_of_range_before_google_call(limit, offset):
    s = snapshot()
    source = Tables(s)
    with pytest.raises(ValueError, match="page size"):
        run(list_assets(source, s, limit=limit, offset=offset))
    assert source.calls == []
