"""Project selection through the normal CLI and chat tool entry points."""

import argparse
from unittest.mock import MagicMock, Mock

import pytest

from knowledge_catalog import domain_cli, domain_projects
from knowledge_catalog.domain_server import domain_tools
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow


def test_project_directory_and_creation_by_cli(tmp_path):
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=tmp_path)
    domain_cli.arguments(parser.add_subparsers())

    def call(*args):
        return domain_cli.run(parser.parse_args(["domains", *args]))

    Workflow(tmp_path).configure(
        project="catalog-east", location="us-east1", allowed_projects=["catalog-east", "catalog-west"],
        project_locations={"catalog-west": ["us-west1"]}, writes_enabled=True,
    )
    row = call("projects")
    assert row["default_project"] == "catalog-east"
    assert [(r["project_id"], r["locations"]) for r in row["projects"]] == [
        ("catalog-east", ["us-east1"]), ("catalog-west", ["us-west1"]),
    ]
    created = call("create", "west", "--title", "West", "--project", "catalog-west", "--location", "us-west1")
    assert created["domain"]["project"] == "catalog-west"
    assert [d["id"] for d in call("list", "--project", "catalog-west")["domains"]] == ["west"]
    assert call("list", "--project", "catalog-east")["domains"] == []
    preview = call("import-google", "west", "--scope-mode", "entry-group")
    assert preview["target"].startswith("projects/catalog-west/locations/us-west1/entryGroups/")
    with pytest.raises(ValueError, match="catalog-west"):
        call("import-google", "west", "--project", "catalog-east", "--scope-mode", "entry-group")


def test_project_discovery_limits_and_error_handling(tmp_path, monkeypatch):
    Workflow(tmp_path).configure(project="configured-project")
    reply = Mock(status_code=200)
    reply.json.return_value = {"projects": [
        {"projectId": "another-project", "displayName": "Another Project", "state": "ACTIVE"},
        {"projectId": "deleted-project", "state": "DELETE_REQUESTED"},
    ], "nextPageToken": "next"}
    session = MagicMock()
    session.__enter__.return_value.get.return_value = reply
    new_session = Mock(return_value=session)
    monkeypatch.setattr(domain_projects.google, "_authorized_session", new_session)
    store = DomainStore(tmp_path / "domains.sqlite3")
    hosted = domain_tools(store, local_project_discovery=False)["list_catalog_projects"](discover=True)
    assert [p["project_id"] for p in hosted["projects"]] == ["configured-project"]
    new_session.assert_not_called()
    tool = domain_tools(store)["list_catalog_projects"]
    first = tool(discover=True)
    assert [p["project_id"] for p in first["projects"]] == ["another-project", "configured-project"]
    assert first["projects"][0]["display_name"] == "Another Project" and not first["projects"][0]["write_enabled"]
    assert first["next_page_token"] == "next"
    reply.json.return_value = {}
    tool(discover=True, page_token="next")
    assert session.__enter__.return_value.get.call_args.kwargs["params"]["pageToken"] == "next"
    reply.status_code = 403
    unavailable = tool(discover=True)
    assert unavailable["discovery_note"] and [p["project_id"] for p in unavailable["projects"]] == ["configured-project"]
    with pytest.raises(CatalogError, match="page"):
        tool(discover=True, page_token="next")


def test_chat_publication_uses_selected_home_and_confirmation(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "domains.sqlite3")
    api = domain_tools(store)
    api["request_domain"]("alpha", "Alpha", project="catalog-west", location="us-west1")
    store.request_domain("legacy", "Legacy")
    publish = api["publish_google_snapshot"]
    with pytest.raises(ValueError, match="Assign"):
        publish("legacy", 1)
    plan = publish("alpha", 1)
    assert plan["project"] == "catalog-west" and plan["location"] == "us-west1"
    assert plan["scope_mode"] == "entry_group" and plan["mode"] == "preview"
    with pytest.raises(ValueError, match="revision"):
        publish("alpha", 2, plan["confirmation"])
    with pytest.raises(ValueError, match="confirmation"):
        publish("alpha", 1, "other-destination")
    applied = {"mode": "published", "project": "catalog-west", "revision": 1}
    importer = Mock(side_effect=[plan, applied])
    monkeypatch.setattr("knowledge_catalog.domain_google_import.import_google", importer)
    assert publish("alpha", 1, plan["confirmation"]) == applied
    assert importer.call_args.kwargs == dict(project="catalog-west", location="us-west1",
                                            scope_mode="entry_group", confirmation=plan["confirmation"])
    assigned = api["assign_domain_home"]("legacy", "catalog-east", "us-east1", 1)
    assert assigned["domain"]["project"] == "catalog-east"
