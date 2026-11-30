import asyncio
import hashlib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIError
from google_directory import BIGQUERY, CRM, DATAPLEX, discover


FIRST, SECOND, NUMBER = "alpha-project", "bravo-project", "100000000001"
EAST, WEST = "us-east1", "us-west1"
STAMP = "ab" * 12


class API:
    def __init__(self):
        self.routes, self.calls = {}, []

    def add(self, url, data, token=None):
        self.routes[url, token] = data

    async def get(self, url, *, params):
        self.calls.append((url, params))
        value = self.routes[url, params.get("pageToken")]
        if isinstance(value, Exception):
            raise value
        return value

    async def current_project(self):
        return FIRST


@pytest.fixture(autouse=True)
def clear_environment(monkeypatch):
    for key in ["KC_READER_PROJECTS", "KC_READER_LOCATIONS", "KC_READER_DESKTOP_PROJECTS", "KC_READER_DESKTOP_LOCATIONS"]:
        monkeypatch.delenv(key, raising=False)


def error(status=403, reason="PERMISSION_DENIED"):
    return GoogleAPIError("Google", status, reason, "test response")


def project(pid=FIRST, number=NUMBER):
    return dict(name=f"projects/{number}", projectId=pid, state="ACTIVE")


def groups_url(pid=FIRST, loc=EAST):
    return f"{DATAPLEX}/projects/{pid}/locations/{loc}/entryGroups"


def datasets_url(pid=FIRST):
    return f"{BIGQUERY}/projects/{pid}/datasets"


def domains_url(pid=FIRST, loc=EAST):
    return f"{DATAPLEX}/projects/{pid}/locations/{loc}/dataDomains"


def group(pid=FIRST, loc=EAST, did="topic", rev=2, stamp=STAMP):
    suffix = hashlib.sha256(f"{did}/{rev}".encode()).hexdigest()[:20]
    return dict(name=f"projects/{pid}/locations/{loc}/entryGroups/kc-{did[:24].rstrip('-')}-r{rev}-{suffix}",
                labels={"kc_managed": "semantic-curation", "kc_schema": "editorial-v1", "kc_revision": str(rev),
                        "kc_domain": did, "kc_snapshot": stamp},
                displayName=f"Topic · revision {rev}", uid=f"group-{pid}-{loc}-{rev}")


def dataset(pid=FIRST, loc=EAST, did="topic", rev=2, stamp=STAMP):
    return dict(datasetReference=dict(projectId=pid, datasetId=f"kc_{did.replace('-', '_')}_r{rev}_{stamp[:12]}"),
                location=loc.upper(), labels=dict(kc_domain=did, kc_snapshot=stamp, kc_editorial="v1"))


def native(pid=FIRST, loc=EAST, did="native-sales"):
    return dict(name=f"projects/{pid}/locations/{loc}/dataDomains/{did}", uid=f"uid-{did}", displayName="Sales")


def binding(domain, did="dataset-" + STAMP, target=None):
    reference = target or f"//bigquery.googleapis.com/projects/{FIRST}/datasets/kc_topic_r2_{STAMP[:12]}"
    return dict(name=domain["name"] + "/bindings/" + did, resource=reference, uid=f"uid-{did}")


def scoped(pid=FIRST, loc=EAST):
    api = API()
    api.add(f"{CRM}/{pid}", project(pid))
    api.add(groups_url(pid, loc), {"entryGroups": [group(pid, loc)]})
    api.add(datasets_url(pid), {})
    api.add(domains_url(pid, loc), {})
    return api


def run(api, **scope):
    return asyncio.run(discover(api, **scope))


def test_directory_preserves_project_region_revision_identity_through_all_pages():
    api = API()
    api.add(CRM + ":search", {"projects": [project()], "nextPageToken": "p2"})
    api.add(CRM + ":search", {"projects": [project(SECOND, "100000000002"), project()]}, "p2")
    api.add(groups_url(FIRST, "-"), {"entryGroups": [group(rev=1), group(loc=WEST, rev=1)], "nextPageToken": "g2"})
    api.add(groups_url(FIRST, "-"), {"entryGroups": [group(rev=2), group(rev=1)]}, "g2")
    api.add(groups_url(SECOND, "-"), {"entryGroups": [group(SECOND, rev=1)]})
    for pid, loc in [(FIRST, EAST), (FIRST, WEST), (SECOND, EAST)]:
        api.add(domains_url(pid, loc), {})
        api.add(datasets_url(pid), {})
    result = run(api)
    assert [(s["project"], s["location"], s["revision"]) for s in result["snapshots"]] == [
        (FIRST, EAST, 2), (FIRST, EAST, 1), (FIRST, WEST, 1), (SECOND, EAST, 1)]
    assert result["complete"] and len(result["native_coverage"]) == 3
    assert all(s["title"] == "Topic" and s["id"] == "topic" for s in result["snapshots"])
    assert all(params["filter"] == 'labels.kc_managed="semantic-curation"'
               for url, params in api.calls if url.endswith("/entryGroups"))


@pytest.mark.parametrize("status,reason", [(408, "DEADLINE_EXCEEDED"), (None, "REQUEST_TIMEOUT"), (None, "CONNECTION_FAILED")])
def test_exhausted_regional_transport_failures_preserve_other_projects(status, reason):
    api = API()
    api.add(CRM + ":search", {"projects": [project(), project(SECOND, "100000000002")]})
    api.add(groups_url(FIRST, "-"), {"entryGroups": [group(rev=3)], "nextPageToken": "more"})
    api.add(groups_url(FIRST, "-"), GoogleAPIError("dataplex.googleapis.com", status, reason, "Retry exhausted."), "more")
    api.add(groups_url(SECOND, "-"), {"entryGroups": [group(SECOND, rev=6)]})
    for pid in (FIRST, SECOND):
        api.add(domains_url(pid), {})
        api.add(datasets_url(pid), {})
    result = run(api)
    assert [(s["project"],s["revision"]) for s in result["snapshots"]] == [(FIRST,3),(SECOND,6)]
    assert result["complete"] is False
    assert result["diagnostics"] == [dict(operation="entryGroups.list", project=FIRST, location=None,
                                          status=status, reason=reason)]


@pytest.mark.parametrize("value", [WEST, WEST.upper(), f"projects/{NUMBER}/locations/{WEST}"])
def test_region_filter_ignores_only_unavailable_locations_outside_its_scope(value):
    api = scoped()
    api.add(datasets_url(), {"unreachable":[value]})
    selected = run(api, project=FIRST, location=EAST)
    assert selected["complete"] and selected["diagnostics"] == []
    api.add(datasets_url(), {"unreachable":[value,EAST]})
    selected = run(api, project=FIRST, location=EAST)
    assert not selected["complete"] and [e["location"] for e in selected["diagnostics"]] == [EAST]


@pytest.mark.parametrize("denied", [True,False])
def test_no_default_project_preserves_cloud_project_search_outcome(denied):
    class NoDefault(API):
        async def current_project(self):
            raise GoogleAPIError("gcloud", None, "PROJECT_UNSET", "No project selected.")
    api = NoDefault()
    api.add(CRM + ":search", error(403) if denied else {"projects":[]})
    result = run(api)
    assert result["snapshots"] == [] and result["complete"] == (not denied)
    assert [item["operation"] for item in result["diagnostics"]] == (["projects.search"] if denied else [])


@pytest.mark.parametrize("error", [GoogleAPIError("gcloud",None,"CLI_AUTHENTICATION","Sign in."),
                                   GoogleAPIError("dataplex.googleapis.com",401,"UNAUTHENTICATED","Expired.")])
def test_authentication_failures_do_not_look_like_partial_discovery(error):
    api = scoped()
    api.add(groups_url(), error)
    with pytest.raises(GoogleAPIError) as caught:
        run(api, project=FIRST, location=EAST)
    assert caught.value is error


def test_canonical_number_alias_and_paginated_formal_assignment_merge_with_group():
    api = scoped()
    api.add(groups_url(), {"entryGroups": [group(NUMBER)]})
    api.add(datasets_url(), {"nextPageToken": "d2"})
    api.add(datasets_url(), {"datasets": [dataset(NUMBER), dataset(NUMBER)]}, "d2")
    record = native(NUMBER)
    api.add(domains_url(), {"nextPageToken": "f2", "dataDomains": [record]})
    api.add(domains_url(), {"dataDomains": [record]}, "f2")
    url = domains_url() + "/native-sales/bindings"
    api.add(url, {"nextPageToken": "a2", "dataDomainBindings": [binding(record, "unrelated", "//storage.googleapis.com/buckets/example")]})
    api.add(url, {"dataDomainBindings": [binding(record)]}, "a2")
    result = run(api, project=FIRST, location=EAST)
    assert result["native_domains"] == []
    snap, = result["snapshots"]
    assert snap["scope_mode"] == "data_domain" and snap["id"] == "topic"
    assert snap["binding"] == native()["name"] and snap["entry_group"] == group()["name"]
    assert snap["uid"] == record["uid"] and snap["assignment_uid"] == binding(record)["uid"]
    assert snap["project"] == FIRST and snap["project_number"] == NUMBER
    assert sum(u == url for u, _ in api.calls) == 2


def test_dataset_labels_alone_are_never_published_without_matching_formal_assignment():
    api = scoped()
    api.add(groups_url(), {})
    api.add(datasets_url(), {"datasets": [dataset()]})
    record = native()
    api.add(domains_url(), {"dataDomains": [record]})
    api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(record, "manual")]})
    result = run(api, project=FIRST, location=EAST)
    assert result["snapshots"] == []
    domain, = result["native_domains"]
    assert domain["editorial_status"] == "unpublished"
    assert domain["bindings"] == [binding(record, "manual")]


def test_formal_snapshot_without_any_entry_group_is_discovered_in_dataset_location():
    api = scoped()
    api.add(groups_url(FIRST, "-"), {})
    api.add(datasets_url(), {"datasets": [dataset()]})
    record = native()
    api.add(domains_url(), {"dataDomains": [record]})
    api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(record)]})
    result = run(api, project=FIRST)
    snap, = result["snapshots"]
    assert result["complete"] and snap["scope_mode"] == "data_domain" and "entry_group" not in snap
    assert snap["location"] == EAST and snap["dataset"] == dataset()["datasetReference"]["datasetId"]


def test_native_empty_directory_and_external_resource_binding_are_explicit():
    api = scoped()
    api.add(groups_url(), {})
    record = native()
    target = binding(record, "shared", f"//bigquery.googleapis.com/projects/{SECOND}/datasets/kc_topic_r2_{STAMP[:12]}")
    api.add(domains_url(), {"dataDomains": [record]})
    url = domains_url() + "/native-sales/bindings"
    api.add(url, {"dataDomainBindings": [target]})
    result = run(api, project=FIRST, location=EAST)
    domain, = result["native_domains"]
    assert domain["revision"] is None and domain["editorial_status"] == "unpublished" and domain["state"] == "native_domain"
    assert domain["bindings"] == [target] and domain["bindings_url"] == url
    assert result["native_coverage"] == [dict(project=FIRST, location=EAST, directory_complete=True)]
    assert result["snapshots"] == [] and domain["bindings_complete"]


@pytest.mark.parametrize("operation", ["domains", "bindings", "datasets"])
def test_partial_permissions_leave_independently_readable_publication_available(operation):
    api = scoped()
    record = native()
    url = domains_url() + "/native-sales/bindings"
    api.add(domains_url(), {"dataDomains": [record]})
    api.add(url, {"dataDomainBindings": [binding(record)]})
    api.add({"domains": domains_url(), "bindings": url, "datasets": datasets_url()}[operation], error())
    if operation == "datasets":
        api.add(datasets_url() + "/" + dataset()["datasetReference"]["datasetId"], error())
    result = run(api, project=FIRST, location=EAST)
    assert not result["complete"] and result["snapshots"][0]["scope_mode"] == "entry_group"
    assert {d["operation"] for d in result["diagnostics"]} == {
        "domains": {"dataDomains.list"}, "bindings": {"dataDomainBindings.list"},
        "datasets": {"datasets.list", "datasets.get"}}[operation]
    assert all(d["status"] == 403 and d["project"] == FIRST for d in result["diagnostics"])
    assert result["native_coverage"][0]["directory_complete"] == (operation != "domains")
    if operation != "domains":
        domain, = result["native_domains"]
        assert domain["editorial_status"] == "unknown"
        assert domain["bindings_complete"] == (operation != "bindings")


def test_missing_expected_dataset_keeps_publication_status_unknown_without_claiming_editorial_data():
    api = scoped()
    record = native()
    api.add(domains_url(), {"dataDomains": [record]})
    api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(record)]})
    api.add(datasets_url() + "/" + dataset()["datasetReference"]["datasetId"], error(404, "NOT_FOUND"))
    result = run(api, project=FIRST, location=EAST)
    assert result["native_domains"][0]["editorial_status"] == "unknown"
    assert result["snapshots"][0]["scope_mode"] == "entry_group"


@pytest.mark.parametrize("failure", [None, 403, 404, "location", "stamp"])
def test_formal_binding_verifies_a_newer_revision_omitted_from_dataset_listing(failure):
    from google_catalog import GoogleCatalog

    api = scoped()
    domain = native()
    api.add(groups_url(), {"entryGroups": [group(did="other", rev=11)]})
    api.add(datasets_url(), {"datasets": [dataset()]})
    api.add(domains_url(), {"dataDomains": [domain]})
    stamp = "cd" * 12
    hidden = dataset(rev=12, stamp=stamp)
    dataset_id = hidden["datasetReference"]["datasetId"]
    target = f"//bigquery.googleapis.com/projects/{FIRST}/datasets/{dataset_id}"
    additional = binding(domain, did="dataset-" + stamp, target=target)
    url = domains_url() + "/native-sales/bindings"
    api.add(url, {"dataDomainBindings": [binding(domain), additional, dict(additional)]})
    resource = datasets_url() + "/" + dataset_id
    if failure == "location":
        hidden["location"] = WEST
    elif failure == "stamp":
        hidden["labels"]["kc_snapshot"] = "00" * 12
    api.add(resource, error(failure, "DENIED" if failure == 403 else "NOT_FOUND") if isinstance(failure, int) else hidden)

    result = asyncio.run(GoogleCatalog(api)("list_domains", {"project": FIRST, "_reader_location": EAST}))
    by_id = {r["id"]: r for r in result["domains"]}
    topic, other = by_id["topic"], by_id["other"]
    assert topic["revision"] == (12 if failure is None else 2)
    assert topic["available_revisions"] == ([12, 2] if failure is None else [2])
    assert topic["revision_discovery"] == ("complete" if failure is None else "partial")
    assert other["revision_discovery"] == "complete" and "revision_diagnostics" not in other
    assert result["complete"] == (failure is None)
    if failure:
        issue, = topic["revision_diagnostics"]
        assert (issue["operation"], issue["domain_id"], issue["revision"]) == ("datasets.get", "topic", 12)
        if isinstance(failure, int):
            assert issue["status"] == failure
        else:
            assert issue["reason"] == "BOUND_DATASET_LABELS_OR_LOCATION_MISMATCH"
    assert sum(u == resource for u, _ in api.calls) == 1
    assert all(u != datasets_url() + "/" + dataset()["datasetReference"]["datasetId"] for u, _ in api.calls)


def test_formal_snapshot_recovered_by_exact_binding_with_no_dataset_listing_grant():
    api = scoped()
    api.add(groups_url(), {})
    api.add(datasets_url(), error())
    owner = native()
    api.add(domains_url(), {"dataDomains": [owner]})
    api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(owner)]})
    api.add(datasets_url() + "/" + dataset()["datasetReference"]["datasetId"], dataset())
    result = run(api, project=FIRST, location=EAST)
    snapshot, = result["snapshots"]
    assert (snapshot["scope_mode"], snapshot["id"], snapshot["revision"]) == ("data_domain", "topic", 2)
    assert [d["operation"] for d in result["diagnostics"]] == ["datasets.list"]


def test_optional_google_api_disabled_and_unreachable_regions_survive_unscoped_listing():
    api = scoped()
    api.add(CRM + ":search", error())
    api.add(CRM + "/" + FIRST, error())
    api.add(groups_url(FIRST, "-"), {"entryGroups": [group()], "unreachable": [WEST]})
    api.add(datasets_url(), error(400, "INVALID_ARGUMENT"))
    result = run(api)
    assert result["snapshots"][0]["project_number"] is None
    assert {(d["operation"], d["reason"]) for d in result["diagnostics"]} == {
        ("projects.search", "PERMISSION_DENIED"), ("projects.get", "PERMISSION_DENIED"),
        ("entryGroups.list", "UNREACHABLE"), ("datasets.list", "INVALID_ARGUMENT")}


def test_unverifiable_project_numbers_produce_a_partial_directory_without_admitting_a_foreign_home():
    api = scoped()
    api.add(CRM + "/" + FIRST, error())
    api.add(groups_url(), {"entryGroups": [group(), group(NUMBER, did="unverified"), group(NUMBER, did="also-hidden")]})
    api.add(datasets_url(), {"datasets": [dataset(NUMBER)]})
    record = native()
    api.add(domains_url(), {"dataDomains": [record, native(NUMBER, did="unverified")]})
    api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(native(NUMBER))]})
    result = run(api, project=FIRST, location=EAST)
    assert [s["id"] for s in result["snapshots"]] == ["topic"]
    domain, = result["native_domains"]
    assert domain["id"] == "native-sales" and not domain["bindings_complete"] and not domain["bindings"]
    assert not result["complete"] and not result["native_coverage"][0]["directory_complete"]
    alias = [item for item in result["diagnostics"] if "resourcemanager.projects.get" in item["reason"]]
    assert sorted(item["operation"] for item in alias) == [
        "dataDomainBindings.list", "dataDomains.list", "datasets.list", "entryGroups.list"]


def test_scanning_by_number_can_read_matching_numeric_resources_without_project_get():
    api = scoped(NUMBER)
    api.add(CRM + "/" + NUMBER, error())
    api.add(groups_url(NUMBER), {"entryGroups": [group(NUMBER), group(FIRST, did="unverified")]})
    result = run(api, project=NUMBER, location=EAST)
    assert [s["project"] for s in result["snapshots"]] == [NUMBER]
    assert any("resourcemanager.projects.get" in item["reason"] for item in result["diagnostics"])


@pytest.mark.parametrize("source", ["project", "region", "wrong_group", "foreign_dataset", "dataset_label", "foreign_domain",
                                    "foreign_assignment", "recreated_group", "recreated_native", "digest_conflict", "group_dataset_conflict"])
def test_mismatched_identities_fail_closed(source):
    api = scoped()
    rows, record = [group()], native()
    if source in ("project", "region", "wrong_group"):
        rows[0]["name"] = {"project": group(SECOND)["name"], "region": group(loc=WEST)["name"],
                           "wrong_group": group(did="other")["name"]}[source]
    if source == "recreated_group":
        rows.append({**rows[0], "uid": "different"})
    api.add(groups_url(), {"entryGroups": rows})
    if source == "foreign_domain":
        api.add(domains_url(), {"dataDomains": [native(SECOND)]})
    if source == "recreated_native":
        api.add(domains_url(), {"dataDomains": [record, {**record, "uid": "different"}]})
    if source == "foreign_assignment":
        api.add(domains_url(), {"dataDomains": [record]})
        api.add(domains_url() + "/native-sales/bindings", {"dataDomainBindings": [binding(native(SECOND))]})
    if source == "foreign_dataset":
        api.add(datasets_url(), {"datasets": [dataset(SECOND)]})
    if source == "dataset_label":
        bad = dataset()
        bad["labels"]["kc_domain"] = "other"
        api.add(datasets_url(), {"datasets": [bad]})
    if source in ("digest_conflict", "group_dataset_conflict"):
        different = dataset(stamp=STAMP[:12] + "cc" * 6)
        api.add(datasets_url(), {"datasets": [dataset(), different] if source == "digest_conflict" else [different]})
    with pytest.raises(ValueError):
        run(api, project=FIRST, location=EAST)


@pytest.mark.parametrize("source", ["repeated_token", "login", "transport", "invalid_request"])
def test_credentials_integrity_and_nonoptional_failures_propagate(source):
    api = scoped()
    if source == "repeated_token":
        api.add(groups_url(), {"nextPageToken": "repeat"})
        api.add(groups_url(), {"nextPageToken": "repeat"}, "repeat")
        with pytest.raises(ValueError, match="token"):
            run(api, project=FIRST, location=EAST)
    else:
        status = {"login": 401, "transport": None, "invalid_request": 400}[source]
        api.add(groups_url(), error(status, "TEST"))
        with pytest.raises(GoogleAPIError) as exc:
            run(api, project=FIRST, location=EAST)
        assert exc.value.status == status


def test_explicit_scope_overrides_environment_and_forbids_path_expressions(monkeypatch):
    monkeypatch.setenv("KC_READER_PROJECTS", SECOND)
    monkeypatch.setenv("KC_READER_LOCATIONS", WEST)
    assert run(scoped(SECOND, WEST))["snapshots"][0]["project"] == SECOND
    assert run(scoped(), project=FIRST, location=EAST)["snapshots"][0]["project"] == FIRST
    api = API()
    for args in [{"project": "alpha/../other"}, {"location": "-"}, {"location": "us-east1,us-west1"}]:
        with pytest.raises(ValueError, match="identifier"):
            run(api, **args)
    assert api.calls == []


@pytest.mark.parametrize("blank", ["", "   "])
def test_desktop_scope_default_and_request_precedence(monkeypatch, blank):
    monkeypatch.setenv("KC_READER_PROJECTS", SECOND)
    monkeypatch.setenv("KC_READER_LOCATIONS", WEST)
    monkeypatch.setenv("KC_READER_DESKTOP_PROJECTS", blank)
    monkeypatch.setenv("KC_READER_DESKTOP_LOCATIONS", blank)
    assert run(scoped(SECOND, WEST))["snapshots"][0]["project"] == SECOND
    monkeypatch.setenv("KC_READER_DESKTOP_PROJECTS", f" {FIRST}, {FIRST} ")
    monkeypatch.setenv("KC_READER_DESKTOP_LOCATIONS", f" {EAST} ")
    assert run(scoped())["snapshots"][0]["project"] == FIRST
    assert run(scoped(SECOND, EAST), project=SECOND)["snapshots"][0]["project"] == SECOND
    assert run(scoped(FIRST, WEST), location=WEST)["snapshots"][0]["location"] == WEST


def test_malformed_desktop_scope_identifies_field_before_google_request(monkeypatch):
    monkeypatch.setenv("KC_READER_DESKTOP_PROJECTS", "alpha-project,../other")
    api = API()
    with pytest.raises(ValueError, match="KC_READER_DESKTOP_PROJECTS"):
        run(api)
    assert api.calls == []
