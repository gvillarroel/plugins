"""Exercise editorial projections, isolated Google homes and opt-in BigQuery Standard SQL semantics."""

import asyncio
from copy import deepcopy
import json
import os

import httpx
import pytest

from test_google_assets import Tables
from test_google_content import snapshot
from counts import catalog_counts, read_counts
from google_api import GoogleAPIClient
from google_catalog import GoogleCatalog
import google_catalog
from reader import SCOPED_URI


MEASURES = ("approved", "pending", "added", "modified", "deleted", "after_acceptance")


def inventory(rows):
    """Independent oracle: apply each proposal by replacing/deleting its key in an approved map."""
    result = {}

    def increment(row, field):
        facets = ["records", "category/" + row["category"]]
        if row["is_definition"]:
            facets.append("definitions")
        if row["is_context"]:
            facets.append("context")
        for facet in facets:
            counts = result.setdefault(facet, dict.fromkeys(MEASURES, 0))
            counts[field] += 1

    accepted = {}
    for row in rows:
        increment(row, row["approval_status"])
        if row["approval_status"] == "approved":
            accepted[row["content_key"]] = row
    for row in rows:
        if row["approval_status"] == "pending":
            increment(row, row["change"])
            if row["change"] == "deleted":
                del accepted[row["content_key"]]
            else:
                accepted[row["content_key"]] = row
    for row in accepted.values():
        increment(row, "after_acceptance")
    return result


def check_result(response, facets):
    zero = dict.fromkeys(MEASURES, 0)
    assert {key: response[key] for key in ("records", "definitions", "context")} == {
        key: facets.get(key, zero) for key in ("records", "definitions", "context")}
    assert response["categories"] == {k.split("/", 1)[1]: v for k, v in facets.items() if k.startswith("category/")}


def versions(s):
    def make(key, category, is_definition, is_context, change=None):
        return {"domain_id": s["id"], "revision": s["revision"], "content_key": "record/" + key,
                "category": category, "is_definition": is_definition, "is_context": is_context, "change": change,
                "approval_status": "pending" if change else "approved", "approved_revision": None if change else 1}

    return [make("glossary/move", "glossary", True, False),
            make("glossary/move", "evaluation", False, True, "modified"),
            make("context/remove", "context", False, True),
            make("context/remove", "context", False, True, "deleted"),
            make("source/new", "source", True, False, "added"),
            make("glossary/stable", "glossary", True, False),
            make("context/other", "context", True, True, "added")]


def relocated(s, project, location, number):
    group = s["entry_group"].replace(s["project"], project).replace(s["location"], location)
    return {**s, "project": project, "project_number": number, "location": location, "entry_group": group}


class AggregateAPI:
    def __init__(self, homes):
        self.homes = homes
        self.calls = []
        self.transform = lambda rows: rows

    async def get(self, url, *, params):
        s, = [s for s, _ in self.homes if f"/projects/{s['project']}/datasets/{s['dataset']}" in url]
        return await Tables(s).get(url, params=params)

    async def query(self, project, location, sql, parameters):
        s, facets = next((s, facets) for s, facets in self.homes
                         if f"`{s['project']}.{s['dataset']}.editorial_content_v1`" in sql)
        assert project == s["project"] and location == s["location"]
        assert "WHERE domain_id = @domain_id AND revision = @revision" in sql
        assert {p["name"]: p["parameterValue"]["value"] for p in parameters} == {
            "domain_id": s["id"], "revision": str(s["revision"])}
        self.calls.append((project, location, s["id"], s["revision"]))
        return self.transform([{"domain_id": s["id"], "revision": s["revision"], "facet": key, "invalid_versions": 0, **v}
                               for key, v in facets.items()])


def test_counts_resolve_concurrent_homonyms_and_historical_scope(monkeypatch):
    a = snapshot("research")
    old = snapshot("research", rev=4)
    b = relocated(a, "other-hub", "europe-west1", "123456780")
    for s in (a, b, old):
        s["title"] = "Research"
    totals = [inventory(versions(a)), inventory(versions(b)[4:]), {}]
    api = AggregateAPI(list(zip([a, b, old], totals)))

    async def discover(client, *, project, location):
        return {"snapshots": [s for s in (a, b, old) if project in (None, s["project"]) and location in (None, s["location"])]}

    monkeypatch.setattr(google_catalog, "discover", discover)
    backend = GoogleCatalog(api)

    async def run():
        ambiguous = await catalog_counts(backend, "@research")
        assert ambiguous["state"] == "ambiguous" and not api.calls
        for s, expected, r in zip((a, b, old), totals, await asyncio.gather(*(
            catalog_counts(backend, SCOPED_URI.format(**s, domain_id=s["id"]), revision=s["revision"])
            for s in (a, b, old)))):
            check_result(r, expected)
            assert r["state"] == "catalog_counts" and r["origin"] == "google_bigquery_counts"
            assert r["table"] == f"//bigquery.googleapis.com/projects/{s['project']}/datasets/{s['dataset']}/tables/editorial_content_v1"
            target = r["read_category"]["arguments"]
            assert target["project"] == s["project"] and target["revision"] == s["revision"]
            assert target["reference"] == SCOPED_URI.format(**s, domain_id=s["id"])
        with pytest.raises(ValueError, match="revision 8"):
            await catalog_counts(backend, "@research", project=a["project"], revision=8)
    asyncio.run(run())
    assert len(api.calls) == 3


@pytest.mark.parametrize("error", ["foreign", "old", "repeated", "invalid_version", "bad_category", "negative",
                                   "measure_type", "pending_breakdown", "total", "after", "max_facet"])
def test_invalid_aggregate_rows_never_become_counts(error):
    s = snapshot()
    api = AggregateAPI([(s, inventory(versions(s)))])

    def wrong(rows):
        record = next(r for r in rows if r["facet"] == "records")
        if error == "repeated":
            return [*rows, record]
        if error == "max_facet":
            next(r for r in rows if r["facet"] == "definitions")["after_acceptance"] = 1000
        else:
            key, value = {"foreign": ("domain_id", "foreign"), "old": ("revision", 2), "invalid_version": ("invalid_versions", 1),
                          "bad_category": ("facet", "category/bogus"), "negative": ("added", -1),
                          "measure_type": ("approved", True), "pending_breakdown": ("pending", 23),
                          "total": ("approved", 23), "after": ("after_acceptance", 23)}[error]
            record[key] = value
        return rows

    api.transform = wrong
    with pytest.raises(ValueError):
        asyncio.run(read_counts(api, s))


def test_empty_verified_revision_returns_zero_and_detects_missing_dataset():
    s = snapshot()
    r = asyncio.run(read_counts(AggregateAPI([(s, {})]), s))
    check_result(r, {})
    api = AggregateAPI([(s, {})])

    async def forbidden(url, *, params):
        raise PermissionError("bigquery.datasets.get")

    api.get = forbidden
    with pytest.raises(PermissionError):
        asyncio.run(read_counts(api, s))
    assert api.calls == []


class InlineRows:
    """Run the production query in GoogleSQL with an in-memory JSON table parameter."""

    def __init__(self, client, s, rows):
        self.client, self.s, self.rows = client, s, rows

    async def get(self, url, *, params):
        return await Tables(self.s).get(url, params=params)

    async def query(self, project, location, sql, parameters):
        table = f"`{project}.{self.s['dataset']}.editorial_content_v1`"
        assert sql.count(table) == 1
        columns = {"domain_id": "STRING", "revision": "INT64", "content_key": "STRING", "category": "STRING",
                   "is_definition": "BOOL", "is_context": "BOOL", "approval_status": "STRING",
                   "approved_revision": "INT64", "change": "STRING"}
        fields = [f"CAST(JSON_VALUE(r, '$.{k}') AS {kind}) AS {k}" for k, kind in columns.items()]
        source = "(SELECT " + ", ".join(fields) + " FROM UNNEST(JSON_QUERY_ARRAY(@fixture)) AS r)"
        params = [*parameters, {"name": "fixture", "parameterType": {"type": "STRING"},
                                "parameterValue": {"value": json.dumps(self.rows)}}]
        return await self.client.query(project, location, sql.replace(table, source), params)


@pytest.mark.skipif(not os.environ.get("KC_READER_COUNTS_TEST_PROJECT"), reason="Set a Google query project for live GoogleSQL.")
def test_live_google_sql_handles_reclassification_changes_duplicates_and_neighbor_revisions():
    project = os.environ["KC_READER_COUNTS_TEST_PROJECT"]
    region = os.environ.get("KC_READER_COUNTS_TEST_LOCATION", "us-central1")
    target = relocated(snapshot(), project, region, "123456789")
    local = versions(target)
    sibling = [{**r, "domain_id": "another"} for r in local]
    historical = [{**r, "revision": target["revision"] - 1} for r in local]
    async def run():
        async with httpx.AsyncClient(timeout=60) as http:
            api = InlineRows(GoogleAPIClient(http), target, [*local, *sibling, *historical])
            r = await read_counts(api, target)
            check_result(r, inventory(local))
            assert r["records"] == dict(approved=3, pending=4, added=2, modified=1, deleted=1, after_acceptance=4)
            assert r["categories"]["glossary"]["approved"] == 2 and r["categories"]["glossary"]["after_acceptance"] == 1
            assert r["definitions"]["after_acceptance"] == 3 and r["context"]["after_acceptance"] == 2
            api.rows = [*sibling, *historical]
            check_result(await read_counts(api, target), {})
            bad_versions = [[*local, deepcopy(local[0])], [local[1]]]
            for key in ("", "  ", "alien/path", "record/source/" + "x" * 1025):
                bad_versions.append([{**local[-1], "content_key": key}])
            for bad in bad_versions:
                api.rows = bad
                with pytest.raises(ValueError, match="scope, record pair or category"):
                    await read_counts(api, target)

    asyncio.run(run())
