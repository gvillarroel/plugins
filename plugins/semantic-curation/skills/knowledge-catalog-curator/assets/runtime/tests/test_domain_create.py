"""Google domain creation uses one fixed ID, a server-side gate and owned operations."""

from unittest.mock import Mock

import pytest

from knowledge_catalog import domain_create as dc
from knowledge_catalog import domain_provider as dp
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow

PROJECT, REGION = "mixed-catalog", "us-central1"
PARENT = f"projects/{PROJECT}/locations/{REGION}"
BINDING = PARENT + "/dataDomains/ventas"
OP = PARENT + "/operations/op-1"
NUMBER_OP = OP.replace(PROJECT, "123456789")
ARGS = dict(
    project=PROJECT,
    location=REGION,
    id="ventas",
    title="Ventas",
    description="Pedidos",
    contact_name="Luz",
    contact_role="owner",
)


@pytest.fixture
def store(tmp_path):
    return DomainStore(tmp_path / "domains.sqlite3")


def allow(store):
    return Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )


def test_allowed_domain_projects_keep_their_own_regions(store):
    other = "second-project"
    home = store.path.parent
    flow = Workflow(home)
    flow.configure(project=PROJECT, location=REGION, allowed_projects=[PROJECT, other], writes_enabled=True)
    assert dc.can_create(home, PROJECT, REGION) and dc.can_create(home, other, REGION)
    flow.configure(update_project_locations={other: ["europe-west1", "europe-west4"]})
    assert dc.can_create(home, other, "europe-west1") and not dc.can_create(home, other, REGION)
    assert dc.can_create(home, PROJECT, REGION) and not dc.can_create(home, PROJECT, "europe-west1")
    with pytest.raises(ValueError, match="project_locations"):
        flow.configure(update_project_locations={"unlisted-project": [REGION]})
    with pytest.raises(ValueError, match="project_locations"):
        flow.configure(update_project_locations={other: ["../../other"]})
    flow.configure(allowed_projects=[PROJECT])
    assert not dc.can_create(home, other, "europe-west1")
    assert flow.config()["project_locations"] == {}
    flow.configure(allowed_projects=[other])
    assert dc.can_create(home, other, REGION)
    assert not dc.can_create(home, PROJECT, REGION)


def test_gate_checks_current_settings_and_preserves_directory_reads(store, monkeypatch):
    network = Mock()
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    monkeypatch.setattr(dp, "list_google_domains", lambda *args: [])
    assert store.list_google_domains(PROJECT, REGION) == {
        "domains": [],
        "operations": [],
        "can_create": False,
    }
    with pytest.raises(ValueError, match="kc configure"):
        store.execute("create_google_domain", ARGS)
    allow(store)
    assert store.list_google_domains(PROJECT, REGION)["can_create"]
    for args in (dict(project="foreign-test"), dict(location="europe-west1")):
        with pytest.raises(ValueError, match="kc configure"):
            store.execute("create_google_domain", ARGS | args)
    (store.path.parent / "config.json").write_text("{bad}", encoding="utf-8")
    assert not store.list_google_domains(PROJECT, REGION)["can_create"]
    with pytest.raises(ValueError, match="kc configure"):
        store.execute("create_google_domain", ARGS)
    network.assert_not_called()


@pytest.mark.parametrize(
    "fields",
    [
        {"id": "bad-"},
        {"id": "ventas/../legal"},
        {"title": " "},
        {"contact_name": ""},
        {"contact_role": "steward"},
        {"description": "x" * 4097},
    ],
)
def test_request_validation_precedes_network(store, monkeypatch, fields):
    allow(store)
    network = Mock()
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    with pytest.raises(ValueError):
        store.execute("create_google_domain", ARGS | fields)
    network.assert_not_called()


def test_creation_sends_only_fixed_payload_and_recovers_registered_operation_after_restart(
    store, monkeypatch
):
    allow(store)
    done = {"name": NUMBER_OP, "done": True, "response": {"name": BINDING, "uid": "remote-uid"}}
    mock = Mock(side_effect=[{"name": NUMBER_OP}, done])
    monkeypatch.setattr(dc._DomainClient, "_request", mock)
    monkeypatch.setattr(dp, "list_google_domains", lambda *args: [])
    result = store.execute("create_google_domain", ARGS)
    assert (result["status"], result["binding"], result["done"]) == ("pending", BINDING, False)
    mock.assert_called_once_with(
        "POST",
        PARENT + "/dataDomains",
        params={"dataDomainId": "ventas"},
        body={
            "displayName": "Ventas",
            "description": "Pedidos",
            "contacts": {"identities": [{"contactName": "Luz", "contactRole": "owner"}]},
        },
    )
    resumed = DomainStore(store.path)
    Workflow(store.path.parent).configure(writes_enabled=False)
    assert resumed.list_google_domains(PROJECT, REGION)["operations"] == [
        {"operation": NUMBER_OP, "binding": BINDING}
    ]
    for project, location, operation in (
        ("foreign-test", REGION, NUMBER_OP),
        (PROJECT, "us-east1", NUMBER_OP),
        (PROJECT, REGION, OP),
        (PROJECT, REGION, "https://outside.test/operations/1"),
    ):
        with pytest.raises(ValueError, match="no record"):
            resumed.google_domain_creation_status(project, location, operation)
    assert mock.call_count == 1
    ready = resumed.google_domain_creation_status(PROJECT, REGION, NUMBER_OP)
    assert ready == {**result, "status": "created", "uid": "remote-uid", "done": True}
    mock.assert_called_with("GET", OP)
    assert not resumed.list_domains()["domains"]  # Binding remains an explicit editorial action.


def test_conflict_or_unknown_remote_state_never_adopts_or_retries(store, monkeypatch):
    allow(store)
    network = Mock(side_effect=CatalogError("Knowledge Catalog HTTP 409: request failed"))
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    with pytest.raises(CatalogError, match="409"):
        store.execute("create_google_domain", ARGS)
    assert network.call_count == 1
    assert store.list_domains() == {"domains": []}
    with pytest.raises(ValueError, match="no record"):
        store.google_domain_creation_status(PROJECT, REGION, OP)
    network.side_effect = CatalogError("transport timeout")
    with pytest.raises(CatalogError, match="timeout"):
        store.execute("create_google_domain", ARGS)
    assert network.call_count == 2


def test_native_creation_and_editorial_requests_share_one_project_reservation(store, monkeypatch):
    from knowledge_catalog.domain_google_restore import restore_google

    other = "second-project"
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT, other], writes_enabled=True
    )
    network = Mock(side_effect=CatalogError("transport timeout"))
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    store.request_domain("existing", "Existing", project=PROJECT, location=REGION)
    with pytest.raises(ValueError, match="belongs to Google project"):
        store.create_google_domain(**(ARGS | {"id": "existing", "project": other}))
    network.assert_not_called()

    with pytest.raises(CatalogError, match="transport timeout"):
        store.create_google_domain(**ARGS)
    reopened = DomainStore(store.path)
    with pytest.raises(ValueError, match="belongs to Google project"):
        reopened.create_google_domain(**(ARGS | {"project": other}))
    with pytest.raises(ValueError, match="belongs to Google project"):
        reopened.request_domain("ventas", "Sales", project=other, location=REGION)
    foreign_binding = BINDING.replace(PROJECT, other)
    with pytest.raises(ValueError, match="belongs to Google project"):
        reopened.request_domain("ventas", "Sales", binding=foreign_binding)
    receipt = {"domain_id": "ventas", "mode": "published", "revision": 1, "binding": foreign_binding,
               "uid": "foreign", "assignment_uid": "foreign-assignment"}
    with pytest.raises(ValueError, match="belongs to Google project"):
        restore_google(reopened, receipt, session=network)
    network.request.assert_not_called()
    assert network.call_count == 1
    assert reopened.request_domain("ventas", "Sales", project=PROJECT, location=REGION)["domain"]["project"] == PROJECT


def test_native_creation_checks_older_registered_operations_before_post(store, monkeypatch):
    other = "second-project"
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT, other], writes_enabled=True
    )
    with store._transaction(write=True) as conn:
        conn.execute("INSERT INTO google_domain_creations VALUES (?,?,?,?)", (PROJECT, REGION, BINDING, OP))
    network = Mock()
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    with pytest.raises(ValueError, match="another project or location"):
        store.create_google_domain(**(ARGS | {"project": other}))
    network.assert_not_called()


@pytest.mark.parametrize(
    "reply",
    [
        {"name": OP.replace(REGION, "europe-west1")},
        {"name": OP.replace(PROJECT, "other-project")},
        {"name": OP, "metadata": {"target": BINDING.replace("ventas", "riesgo")}},
        {"name": OP, "done": True},
        {"name": OP, "done": 1},
        {"name": OP, "error": {"code": 7}},
        {"name": OP, "done": True, "response": {"name": BINDING, "uid": ""}},
        {"name": OP, "done": True, "response": {"name": BINDING.replace("ventas", "riesgo"), "uid": "xyz"}},
    ],
)
def test_misattributed_or_malformed_operations_rejected(store, monkeypatch, reply):
    allow(store)
    monkeypatch.setattr(dc._DomainClient, "_request", Mock(return_value=reply))
    with pytest.raises(CatalogError):
        store.execute("create_google_domain", ARGS)
    with pytest.raises(ValueError):
        store.google_domain_creation_status(PROJECT, REGION, OP)


def test_operation_failure_uses_only_code_and_rejects_redirected_operation(store, monkeypatch):
    allow(store)
    network = Mock(
        side_effect=[
            {"name": OP},
            {"name": OP + "2"},
            {"name": OP, "done": True, "error": {"code": 7, "message": "secret"}},
        ]
    )
    monkeypatch.setattr(dc._DomainClient, "_request", network)
    store.execute("create_google_domain", ARGS)
    with pytest.raises(CatalogError):
        store.google_domain_creation_status(PROJECT, REGION, OP)
    result = store.google_domain_creation_status(PROJECT, REGION, OP)
    assert result["status"] == "failed" and result["error_code"] == 7 and "secret" not in str(result)
