import asyncio
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_catalog import GoogleCatalog
from reader import NATIVE_URI, consumption, find_domains
from test_google_directory import API, BIGQUERY, CRM, DATAPLEX, EAST, FIRST, NUMBER, STAMP
from test_google_directory import binding, dataset, error, native, project


def native_fixture(*, owner=FIRST, managed=True):
    api = API()
    api.add(f"{CRM}/{FIRST}", project())
    domain = native(owner, EAST, "research")
    url = f"{DATAPLEX}/projects/{FIRST}/locations/{EAST}/dataDomains/research"
    api.add(url, domain)
    assigned = [binding(domain, did="docs", target="//storage.googleapis.com/projects/_/buckets/research-documents")]
    published = dataset()
    if managed:
        assigned.append(binding(domain))
        api.add(f"{BIGQUERY}/projects/{FIRST}/datasets/" + published["datasetReference"]["datasetId"], published)
    api.add(url + "/bindings", {"dataDomainBindings": assigned})
    ref = NATIVE_URI.format(project=FIRST, location=EAST, domain_id="research")
    return api, url, ref


def test_qualified_native_reference_reads_only_its_own_domain_bindings_and_dataset():
    api, url, ref = native_fixture()
    catalog = GoogleCatalog(api)
    page = asyncio.run(consumption(catalog, ref))
    assert page["domain"]["reference"] == ref and page["editorial_status"] == "published"
    assert page["uid"] == "uid-research" and {x["id"] for x in page["publications"]} == {"topic"}
    assert page["publications"][0]["dataset"] == f"kc_topic_r2_{STAMP[:12]}"
    assert [u for u, _ in api.calls] == [f"{CRM}/{FIRST}", url, url + "/bindings",
        f"{BIGQUERY}/projects/{FIRST}/datasets/kc_topic_r2_{STAMP[:12]}"]
    result = asyncio.run(find_domains(catalog, query=ref))
    assert result["total"] == 1 and result["domains"][0]["reference"] == ref


def test_resource_grant_can_resolve_a_numeric_owner_without_project_directory_access():
    api, url, ref = native_fixture(owner=NUMBER, managed=False)
    api.add(f"{CRM}/{FIRST}", error())
    result = asyncio.run(consumption(GoogleCatalog(api), ref))
    assert result["domain"]["project"] == FIRST and result["domain"]["project_number"] == NUMBER
    assert result["editorial_status"] == "unpublished" and len(result["bindings"]) == 1
    assert [d["operation"] for d in result["diagnostics"]] == ["projects.get"]
    assert [u for u, _ in api.calls] == [f"{CRM}/{FIRST}", url, url + "/bindings"]


def test_metadata_denial_is_an_unknown_publication_and_a_visible_binding():
    api, _, ref = native_fixture()
    api.add(f"{BIGQUERY}/projects/{FIRST}/datasets/kc_topic_r2_{STAMP[:12]}", error())
    page = asyncio.run(consumption(GoogleCatalog(api), ref))
    assert page["editorial_status"] == "unknown" and "publications" not in page
    assert len(page["bindings"]) == 2 and page["bindings_complete"]
    assert page["diagnostics"][0]["operation"] == "datasets.get"


def test_verified_and_unverified_bindings_keep_publication_coverage_partial():
    api, url, ref = native_fixture()
    second_stamp = "34" * 12
    other = dataset(did="other", rev=1, stamp=second_stamp)
    dataset_id = other["datasetReference"]["datasetId"]
    api.routes[url + "/bindings", None]["dataDomainBindings"].append(binding(native(did="research"),
        did="dataset-" + second_stamp, target=f"//bigquery.googleapis.com/projects/{FIRST}/datasets/{dataset_id}"))
    api.add(f"{BIGQUERY}/projects/{FIRST}/datasets/{dataset_id}", {**other, "location": "US-WEST1"})
    page = asyncio.run(consumption(GoogleCatalog(api), ref))
    assert page["editorial_status"] == "published" and page["publications_complete"] is False
    assert [record["id"] for record in page["publications"]] == ["topic"]
    assert len(page["bindings"]) == 3
    assert page["diagnostics"][0]["reason"] == "BOUND_DATASET_LABELS_OR_LOCATION_MISMATCH"


def test_repeated_binding_does_not_duplicate_a_publication_or_request_metadata_twice():
    api, url, ref = native_fixture()
    rows = api.routes[url + "/bindings", None]["dataDomainBindings"]
    rows.append(dict(rows[-1]))
    page = asyncio.run(consumption(GoogleCatalog(api), ref))
    assert len(page["publications"]) == 1 and len(page["bindings"]) == 2 and page["publications_complete"]
    assert len([call for call in api.calls if call[0].startswith(BIGQUERY)]) == 1


def test_missing_or_denied_native_get_preserves_google_diagnostic():
    api, url, ref = native_fixture()
    api.add(url, error(403, "PERMISSION_DENIED"))
    page = asyncio.run(consumption(GoogleCatalog(api), ref))
    assert page["state"] == "discovery_incomplete" and page["diagnostics"][0]["operation"] == "dataDomains.get"
    assert not page["complete"] and page["choices"] == []
    assert [u for u, _ in api.calls] == [f"{CRM}/{FIRST}", url]


@pytest.mark.parametrize("wrong", [native(did="sibling"), native(pid="another-project", did="research")])
def test_exact_native_get_rejects_a_sibling_or_a_different_owner(wrong):
    api, url, ref = native_fixture()
    api.add(url, wrong)
    with pytest.raises(ValueError):
        asyncio.run(consumption(GoogleCatalog(api), ref))
    assert [u for u, _ in api.calls] == [f"{CRM}/{FIRST}", url]
