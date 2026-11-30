from copy import deepcopy
from contextlib import asynccontextmanager
import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from test_google_content import Source, run, snapshot, version
from google_api import GoogleAPIError
from google_catalog import GoogleCatalog
from google_directory import BIGQUERY, DATAPLEX
from main import create_server
from reader import consumption, find_domains
from records import read_catalog_value
from snapshot_ref import parse_reference, publication_reference


class ExactReads(Source):
    """Google responses for one dataset/group only. Any collection lookup fails the test."""

    def __init__(self, s, description="a"):
        rows = [version(s, description, key="domain/description"),
                version(s, "b", key="domain/purpose")]
        for row in rows:
            row.update(category="context", is_definition=False, is_context=True)
        super().__init__(s, rows)
        self.group = s["entry_group"]
        self.number_group = self.group.replace(s["project"], s["project_number"], 1)
        self.labels = {"kc_managed": "semantic-curation", "kc_schema": "editorial-v1",
                       "kc_revision": str(s["revision"]), "kc_domain": s["id"], "kc_snapshot": s["snapshot"]}
        self.uid = self.alias_uid = s["entry_group_uid"]
        self.dataset = {"datasetReference": {"projectId": s["project"], "datasetId": s["dataset"]},
                        "location": s["location"], "labels": {**self.labels, "kc_editorial": "v1"}}
        self.anchor = next(iter(self.entries))
        self.reference = publication_reference({**s, "scope_mode": "entry_group"}, self.anchor)
        self.denied = None

    async def get(self, url, *, params=None):
        self.gets.append(url)
        if self.denied and self.denied in url:
            raise GoogleAPIError("dataplex", 403, "PERMISSION_DENIED", "Test denial")
        if url == f"{DATAPLEX}/{self.group}":
            return {"name": self.group, "uid": self.uid, "labels": dict(self.labels), "displayName": "Test"}
        if url == f"{DATAPLEX}/{self.number_group}":
            return {"name": self.number_group, "uid": self.alias_uid}
        if url == f"{BIGQUERY}/projects/{self.s['project']}/datasets/{self.s['dataset']}":
            return deepcopy(self.dataset)
        path = url.removeprefix(DATAPLEX + "/")
        if path.startswith((self.group + "/entries/", self.number_group + "/entries/")):
            assert params == {"view": "FULL"}
            lookup = path.replace(self.group + "/", self.number_group + "/", 1)
            if lookup not in self.entries:
                raise GoogleAPIError("dataplex", 404, "NOT_FOUND", "Missing record")
            return {**deepcopy(self.entries[lookup]), "name": path}
        raise AssertionError("Unscoped Google lookup: " + url)


def test_opaque_publication_receipt_round_trip_across_reader_tools_and_pages():
    s = snapshot(rev=4)
    api = ExactReads(s)
    call = GoogleCatalog(api)
    pin = api.reference
    found = run(find_domains(call, pin))
    assert [(d["reference"], d["revision"]) for d in found["domains"]] == [(pin, 4)]
    assert len(api.gets) == 4
    assert not api.queries
    pending = run(consumption(call, pin, status="pending", limit=1))
    assert pending["snapshot_reference"] == pin and pending["total"] == 2
    assert pending["origin"] == "google_snapshot"
    page_args = pending["next_page"]["arguments"]
    assert (page_args["reference"], page_args["revision"], page_args["status"]) == (pin, 4, "pending")
    more = run(consumption(call, **page_args))
    assert more["snapshot_reference"] == pin
    assert [row["content_key"] for row in more["records"]] == ["domain/purpose"]
    record = run(read_catalog_value(call, **pending["records"][0]["read_record"]["arguments"]))
    assert record["value"] == "a" and record["domain"]["reference"] == pin
    empty = run(consumption(call, pin, status="approved"))
    assert empty["total"] == 0 and empty["snapshot_reference"] == pin
    before = len(api.gets)
    with pytest.raises(ValueError, match="revision 5"):
        run(consumption(call, pin, revision=5))
    with pytest.raises(ValueError, match="origin='google'"):
        run(consumption(call, pin, origin="workspace"))
    with pytest.raises(ValueError, match="conflicts"):
        run(consumption(call, pin, project="other-project"))
    with pytest.raises(ValueError, match="conflicts"):
        run(find_domains(call, pin, location="us-east1"))
    assert before == len(api.gets)


def test_snapshot_uri_is_a_readable_mcp_resource_and_a_tool_argument():
    api = ExactReads(snapshot())

    @asynccontextmanager
    async def connect():
        yield GoogleCatalog(api)

    async def client_reads():
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            response = await client.read_resource(api.reference)
            header = json.loads(response.contents[0].text)
            assert header["reference"] == api.reference and header["revision_discovery"] == "pinned"
            assert header["available_revisions"] == [api.s["revision"]]
            result = await client.call_tool("get_domain_consumption", {"reference": api.reference, "status": "pending", "limit": 1})
            assert not result.isError and result.structuredContent["snapshot_reference"] == api.reference
            assert json.loads(result.content[0].text)["total"] == 2
    run(client_reads())


def test_same_editorial_id_revision_and_record_key_in_two_projects_have_independent_receipts():
    first = ExactReads(snapshot(), "first publication")
    second_scope = snapshot()
    second_scope.update(project="second-project", project_number="987654321", entry_group_uid="second-group",
                        entry_group=second_scope["entry_group"].replace("my-catalog", "second-project"))
    second = ExactReads(second_scope, "second publication")

    class Homes:
        async def get(self, url, *, params=None):
            owner = url.split("/projects/", 1)[1].split("/")[0]
            by_owner = {value: api for api in (first, second) for value in (api.s["project"], api.s["project_number"])}
            return await by_owner[owner].get(url, params=params)

        async def query(self, project, location, sql, parameters):
            api = {first.s["project"]: first, second.s["project"]: second}[project]
            return await api.query(project, location, sql, parameters)

    call = GoogleCatalog(Homes())
    for api, value in ((first, "first publication"), (second, "second publication")):
        record = run(read_catalog_value(call, api.reference, "domain/description", 7, "pending"))
        assert record["value"] == value and record["domain"]["project"] == api.s["project"]
    # Even an equal fingerprint/dataset ID in different Google projects is insufficient.
    assert first.s["dataset"] == second.s["dataset"] and first.reference != second.reference
    transplanted = first.reference.replace("my-catalog", "second-project")
    with pytest.raises(ValueError, match="entry group"):
        run(consumption(call, transplanted))


@pytest.mark.parametrize("corruption", ["group_uid", "alias", "stamp", "dataset_owner", "dataset_region",
                                        "dataset_label", "logical_owner", "logical_uid", "row_key", "approval",
                                        "table", "source", "rev", "aspect", "entry_type"])
def test_unverified_publication_never_runs_a_query_even_for_an_empty_approved_filter(corruption):
    api = ExactReads(snapshot())
    entry = api.entries[api.anchor]
    aspect = next(iter(entry["aspects"].values()))["data"]
    if corruption == "group_uid":
        api.uid = "new-group"
    elif corruption == "alias":
        api.alias_uid = "other-uid"
    elif corruption == "stamp":
        api.labels["kc_snapshot"] = "f" * 24
    elif corruption == "dataset_owner":
        api.dataset["datasetReference"]["projectId"] = "other-project"
    elif corruption == "dataset_region":
        api.dataset["location"] = "US"
    elif corruption == "dataset_label":
        api.dataset["labels"]["kc_domain"] = "other-domain"
    elif corruption == "logical_owner":
        aspect["domain_resource"] = "projects/123456789/locations/us-central1/dataDomains/formal"
    elif corruption == "logical_uid":
        aspect["domain_uid"] = "other-uid"
    elif corruption == "row_key":
        aspect["content_key"] = "context/different"
    elif corruption == "approval":
        aspect["approval_status"] = "approved"
    elif corruption == "table":
        aspect["table_resource"] = "another table"
    elif corruption == "source":
        entry["entrySource"]["system"] = "another system"
    elif corruption == "rev":
        aspect["revision"] += 1
    elif corruption == "aspect":
        entry["aspects"] = {}
    else:
        entry["entryType"] = "projects/my-catalog/locations/other/entryTypes/other"
    with pytest.raises(ValueError):
        run(consumption(GoogleCatalog(api), api.reference, status="approved"))
    assert not api.queries


def test_formal_index_is_not_consumed_as_a_physical_owner_and_denials_stay_visible():
    formal = snapshot(formal=True)
    api = ExactReads(formal)
    assert publication_reference(formal, api.anchor) is None
    with pytest.raises(ValueError, match="ownership"):
        run(consumption(GoogleCatalog(api), api.reference))
    assert not api.queries
    api = ExactReads(snapshot())
    for part in ("/entryGroups/", "/entries/", "/datasets/"):
        api.denied = part
        with pytest.raises(GoogleAPIError) as error:
            run(consumption(GoogleCatalog(api), api.reference))
        assert error.value.status == 403
    api.denied = None
    with pytest.raises(GoogleAPIError) as missing:
        run(consumption(GoogleCatalog(api), api.reference.rsplit("/", 1)[0] + "/" + "f" * 64))
    assert missing.value.status == 404 and not api.queries


def test_denied_query_preserves_the_original_error_and_physical_resource():
    class DeniedQuery(ExactReads):
        async def query(self, project, location, sql, parameters):
            assert (project, location) == (self.s["project"], self.s["location"])
            assert self.s["dataset"] in sql
            raise GoogleAPIError("bigquery", 403, "JOB_PERMISSION", "The query project denied the job.")
    api = DeniedQuery(snapshot())
    with pytest.raises(GoogleAPIError, match="JOB_PERMISSION"):
        run(consumption(GoogleCatalog(api), api.reference))
    assert len(api.gets) == 4


@pytest.mark.parametrize("tail", ["", "https://offsite.test", "../../entryGroups", "a" * 130])
def test_invalid_pins_fail_before_network(tail):
    api = ExactReads(snapshot())
    with pytest.raises(ValueError, match="snapshot_reference"):
        run(consumption(GoogleCatalog(api), api.reference.rsplit("/", 1)[0] + "/" + tail))
    assert not api.gets and not api.queries
    assert parse_reference("kc-domain://catalog/science") is None
