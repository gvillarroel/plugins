"""Project and location ownership for new, legacy and restored editorial domains."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import test_domain_google_import as simulated_google

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_google_entries import group_name
from knowledge_catalog.domain_google_export import google_package
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_query import _published_receipt, read_google_domain_content
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domain_google_sync import sync_once
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.workflow import Workflow

REGION = "us-central1"
ONE = "first-project"
TWO = "second-project"


def test_directory_filters_registered_homes_within_one_project(tmp_path):
    store = DomainStore(tmp_path / "workspace.db")
    for name, project, location in (("alpha", ONE, REGION), ("beta", ONE, "us-west1"), ("gamma", TWO, REGION)):
        store.request_domain(name, "Research", project=project, location=location)
    before = store.list_domains()
    assert [d["id"] for d in store.list_domains(ONE)["domains"]] == ["alpha", "beta"]
    scoped = store.list_domains(ONE, REGION)
    assert (scoped["project"], scoped["location"], [d["id"] for d in scoped["domains"]]) == (ONE, REGION, ["alpha"])
    assert store.list_domains(ONE, "us-west2") == {"project":ONE, "location":"us-west2", "domains":[]}
    assert store.list_domains() == before


def test_select_home_and_refuse_wrong_destination_before_cloud_io(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "workspace.db")
    for missing in ({}, {"project": ONE}, {"location": REGION}):
        with pytest.raises(ValueError):
            store.execute("request_domain", {"id": "new", "title": "New", **missing})
    store.execute("request_domain", {"id": "one", "title": "Same", "project": ONE, "location": REGION})
    store.request_domain("two", "Same", project=TWO, location="europe-west1", parent_id="one")
    assert [r["id"] for r in store.list_domains(project=ONE)["domains"]] == ["one"]
    reopened = DomainStore(store.path)
    assert reopened.open_domain("two")["domain"]["project"] == TWO
    assert reopened.open_domain("two")["hierarchy"]["parent"]["id"] == "one"
    assert import_google(store, "two", scope_mode="entry_group")["target"].startswith(
        f"projects/{TWO}/locations/europe-west1/entryGroups/")
    with pytest.raises(ValueError, match="belongs"):
        sync_once(store, "two", ONE, REGION)
    with pytest.raises(ValueError, match="belongs"):
        import_google(store, "two", TWO, REGION)
    with pytest.raises(ValueError, match="belongs"):
        store.assign_domain_home("one", TWO, REGION)
    monkeypatch.setattr(domain_provider, "domain_context", lambda *a: pytest.fail("foreign cloud request"))
    foreign = f"projects/{TWO}/locations/{REGION}/dataDomains/example"
    with pytest.raises(ValueError, match="belongs"):
        store.domain_action("one", "update", 1, {"binding": foreign})
    with pytest.raises(ValueError, match="belongs"):
        store.request_domain("new", "New", binding=foreign, project=ONE, location=REGION)


def test_home_assignment_keeps_existing_digests_and_is_atomic(tmp_path):
    store = DomainStore(tmp_path / "workspace.db")
    store.request_domain("draft", "Draft")
    before = google_package(store, "draft", ONE, REGION, scope_mode="entry_group")[0]
    store.assign_domain_home("draft", ONE, REGION, expected_revision=1)
    after = google_package(store, "draft", scope_mode="entry_group")[0]
    assert (before["sha256"], before["confirmation"]) == (after["sha256"], after["confirmation"])
    assert after["sourceDomain"]["revision"] == 1
    store.request_domain("race", "Race")

    def choose(project):
        try:
            return store.assign_domain_home("race", project, REGION)["domain"]["project"]
        except ValueError:
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(choose, (ONE, TWO)))
    assert results.count(None) == 1
    assert store.open_domain("race")["domain"]["project"] in results


def saved_receipt(conn, domain, project, rev):
    digest = hashlib.sha256(f"{project}/{domain}/{rev}".encode()).hexdigest()
    group = group_name(project, REGION, domain, rev, digest[:24])
    dataset = f"kc_{domain}_r{rev}_{digest[:12]}"
    receipt = {"mode": "published", "scope_mode": "entry_group", "project": project, "location": REGION, "entry_group": group,
               "entry_group_uid": "uid-" + project, "domain_id": domain, "revision": rev,
               "confirmation": digest, "snapshot": digest[:24], "dataset": dataset, "editorial_content_version": "v1",
               "resource": f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}",
               "counts": {"editorial_content_v1": 1}, "row_sha256": {"editorial_content_v1": digest}}
    conn.execute("INSERT INTO google_import_receipts VALUES (?,?,?,?)",
                 (domain, group, "complete/" + digest, json.dumps(receipt)))
    return receipt


def test_legacy_receipts_in_multiple_projects_require_a_home_for_implicit_reads(tmp_path):
    store = DomainStore(tmp_path / "legacy.db")
    for name in ("unambiguous", "several", "offline"):
        store.request_domain(name, name.title())
    for revision in range(1, 7):
        store.domain_action("several", "update", revision, {"description": f"Revision {revision + 1}"})
    with store._transaction(write=True) as conn:
        saved_receipt(conn, "unambiguous", TWO, 1)
        saved_receipt(conn, "several", ONE, 1)
        other = saved_receipt(conn, "several", TWO, 7)
    store = DomainStore(store.path)
    assert store.open_domain("unambiguous")["domain"]["project"] == TWO
    assert store.open_domain("offline")["domain"]["project"] is None
    assert store.open_domain("several", include_google_revision=True)["domain"]["project"] is None
    assert store.open_domain("several")["domain"]["storage"]["reason"] == "multiple_homes"
    with pytest.raises(ValueError, match="several projects"):
        _published_receipt(store, "several", None, None)
    with pytest.raises(ValueError, match="registered"):
        store.assign_domain_home("several", "third-project", REGION)
    store.assign_domain_home("several", ONE, REGION)
    assert _published_receipt(store, "several", None, None)[0]["project"] == ONE
    with pytest.raises(ValueError, match="belongs"):
        _published_receipt(store, "several", 7, other)


def test_two_projects_publish_restore_and_read_their_own_versions(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "source" / "catalog.db")
    fresh = DomainStore(tmp_path / "restored" / "catalog.db")
    Workflow(store.path.parent).configure(project=ONE, location=REGION,
                                          allowed_projects=[ONE, TWO], writes_enabled=True)
    for name, project in (("one", ONE), ("two", TWO)):
        monkeypatch.setattr(simulated_google, "PROJECT", project)
        monkeypatch.setattr(simulated_google, "SCOPE", f"projects/{project}/locations/{REGION}")
        cloud = simulated_google.Cloud()
        store.request_domain(name, name.title(), project=project, location=REGION)
        store.domain_action(name, "add", 1, {"kind": "glossary", "id": "shared", "title": name.title()})
        preview = import_google(store, name, owner_name="Owner")
        receipt = import_google(store, name, owner_name="Owner", confirmation=preview["confirmation"], session=cloud)
        assert receipt["binding"].startswith(f"projects/{project}/locations/{REGION}/")
        restore_google(fresh, receipt, session=cloud)
        retried = import_google(fresh, name, owner_name="Owner", expected_revision=receipt["revision"],
                                confirmation=receipt["confirmation"], session=cloud)
        assert retried == {**receipt, "mode": "previously_published"}
        rows = read_google_domain_content(fresh, name, kind="glossary", status="pending", session=cloud)
        assert rows["project"] == project and rows["location"] == REGION
        assert [row["label"] for row in rows["rows"]] == [name.title()]
        source = store.open_domain(name)["domain"]["storage"]
        restored = fresh.open_domain(name)["domain"]["storage"]
        assert source["state"] == "local_ahead" and restored["state"] == "at_google_revision"
        assert source["scope_mode"] == restored["scope_mode"] == "data_domain"
        assert source["project"] == restored["project"] == project
        assert source["resource"] == restored["resource"] == receipt["resource"]
        assert source["google_revision"] == restored["google_revision"] == receipt["revision"]
    assert {d["id"]: d["project"] for d in fresh.list_domains()["domains"]} == {"one": ONE, "two": TWO}
