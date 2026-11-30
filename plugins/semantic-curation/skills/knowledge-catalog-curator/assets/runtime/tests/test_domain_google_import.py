"""Replay the Google HTTP contracts without creating cloud resources."""

import json
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlparse

import pytest

from knowledge_catalog import domain_provider
from knowledge_catalog.domain_google_export import google_package
from knowledge_catalog.domain_google_import import import_google, wire_row
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow

PROJECT = "catalog-project"
REGION = "us-central1"
SCOPE = f"projects/{PROJECT}/locations/{REGION}"


class Reply:
    def __init__(self, value, status=200):
        self.status_code, self.value = status, value

    def json(self):
        return self.value


class Cloud:
    def __init__(self):
        self.domains, self.datasets, self.jobs, self.tables = {}, {}, {}, {}
        self.bindings, self.operations, self.writes = {}, {}, []
        self.forbid_read, self.forbid_binding, self.wrong_rows = False, False, False
        self.hide_missing = False
        self.creation_conflict = False

    def done(self, resource):
        name = f"{SCOPE}/operations/job-{len(self.operations)}"
        op = {"name": name, "done": True, "response": resource}
        self.operations[name] = op
        return op

    def request(self, method, url, **kwargs):
        assert kwargs["allow_redirects"] is False
        host, path, query = urlparse(url).netloc, urlparse(url).path, parse_qs(urlparse(url).query)
        assert host in {
            "dataplex.googleapis.com",
            "bigquery.googleapis.com",
            "cloudresourcemanager.googleapis.com",
        }
        if method == "POST":
            self.writes.append((path, query))
        if host.startswith("cloudresourcemanager"):
            return Reply({"projectId": PROJECT, "projectNumber": "123456789"})
        if host.startswith("dataplex"):
            path = path.removeprefix("/v1/")
            if "/operations/" in path:
                return Reply(self.operations[path])
            if method == "GET":
                if self.forbid_read or (
                    self.hide_missing and path not in self.domains and path not in self.bindings
                ):
                    return Reply({}, 403)
                value = self.bindings.get(path) if "/bindings/" in path else self.domains.get(path)
                return Reply(value, 200 if value else 404)
            if path.endswith("/dataDomains"):
                name = path + "/" + query["dataDomainId"][0]
                if "validateOnly" in query:
                    return Reply({"name": "", "metadata": {}, "done": True})
                if self.creation_conflict or name in self.domains:
                    return Reply({}, 409)
                assert name not in self.domains
                remote = {"name": name, "uid": "uid-" + name.split("/")[-1], **kwargs["json"]}
                self.domains[name] = remote
                return Reply(self.done(remote))
            assert path.endswith("/bindings")
            if self.forbid_binding:
                return Reply({}, 403)
            if "validateOnly" in query:
                return Reply(self.done({}))
            name = path + "/" + query["dataDomainBindingId"][0]
            assert name not in self.bindings
            res = {"name": name, "uid": "uid-" + name.rsplit("/", 1)[1], **kwargs["json"]}
            self.bindings[name] = res
            return Reply(self.done(res))
        if path.endswith("/datasets") and method == "POST":
            body = kwargs["json"]
            key = body["datasetReference"]["datasetId"]
            assert key not in self.datasets
            self.datasets[key] = {**body, "creationTime": "222333"}
            return Reply(self.datasets[key])
        if path.startswith("/upload/"):
            parsed = BytesParser(policy=policy.default).parsebytes(
                ("Content-Type: " + kwargs["headers"]["Content-Type"] + "\r\n\r\n").encode() + kwargs["data"]
            )
            metadata, media = parsed.iter_parts()
            job = json.loads(metadata.get_payload(decode=True))
            self.jobs[job["jobReference"]["jobId"]] = {**job, "status": {"state": "DONE"}}
            load = job["configuration"]["load"]
            self.save_table(
                load["destinationTable"],
                load["schema"],
                [json.loads(row) for row in media.get_payload(decode=True).splitlines()],
            )
            return Reply(job)
        if "/jobs/" in path:
            job = self.jobs.get(path.rsplit("/", 1)[1])
            return Reply(job, 200 if job else 404)
        names = path.split("/datasets/")[1].split("/")
        if len(names) == 1:
            ds = self.datasets.get(names[0])
            return Reply(ds, 200 if ds else 404)
        if method == "POST":
            body = kwargs["json"]
            table_id = names[0], body["tableReference"]["tableId"]
            if table_id in self.tables:
                return Reply({}, 409)
            self.save_table(body["tableReference"], body["schema"], [])
            self.tables[table_id][0].update({key: body[key] for key in ("description", "labels") if key in body})
            return Reply(body)
        table, rows = self.tables.get((names[0], names[2]), ({}, []))
        if names[-1] == "data":
            assert query["formatOptions.useInt64Timestamp"] == ["true"]
            cursor = int(query.get("pageToken", ["0"])[0])
            selected = rows[cursor : cursor + 1]
            wire = [wire_row(table["schema"]["fields"], r) for r in selected]
            if self.wrong_rows and wire:
                wire[0]["f"][0]["v"] = "another-domain"
            return Reply(
                {
                    "totalRows": str(len(rows)),
                    "rows": wire,
                    "pageToken": str(cursor + 1) if cursor + 1 < len(rows) else "",
                }
            )
        return Reply(table, 200 if table else 404)

    def save_table(self, reference, schema, rows):
        self.tables[(reference["datasetId"], reference["tableId"])] = (
            {"tableReference": reference, "schema": schema, "type": "TABLE", "numRows": str(len(rows))},
            rows,
        )


def confirmed(store, name, **overrides):
    settings = {"owner_name": "Ana", **overrides}
    plan = import_google(store, name, PROJECT, REGION, **settings)
    return {**settings, "confirmation": plan["confirmation"]}


@pytest.fixture
def workspace(tmp_path):
    store = DomainStore(tmp_path / "domains.sqlite3")
    store.request_domain("padre", "Padre")
    store.request_domain("hijo", "Hijo", parent_id="padre")
    for name in ("padre", "hijo"):
        store.domain_action(name, "add", 1, {"kind": "source", "id": "compartido", "title": name})
        store.domain_action(name, "add", 2, {"kind": "glossary", "id": "otro", "title": name + "-dos"})
        store.domain_action(name, "review", 3)
        store.domain_action(name, "publish", 4)
    Workflow(store.path.parent).configure(
        project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True
    )
    return store


def test_published_tree_retries_iam_loads_once_and_preserves_identifiers(workspace, monkeypatch):
    store, cloud = workspace, Cloud()
    child = confirmed(store, "hijo")
    with pytest.raises(CatalogError, match="parent"):
        import_google(store, "hijo", PROJECT, REGION, session=cloud, **child)
    assert not cloud.writes
    parent = confirmed(store, "padre")
    cloud.forbid_binding = True
    with pytest.raises(CatalogError, match="403"):
        import_google(store, "padre", PROJECT, REGION, session=cloud, **parent)
    assert len(cloud.datasets) == 1 and len(cloud.jobs) == 3
    cloud.forbid_binding = False
    first = import_google(store, "padre", PROJECT, REGION, session=cloud, **parent)
    assert first["mode"] == "published" and len(cloud.datasets) == 1 and len(cloud.jobs) == 3
    assert store.open_domain("padre")["hierarchy"]["subdomains"] == [{"id": "hijo", "title": "Hijo"}]
    previous_writes = len(cloud.writes)
    again = import_google(store, "padre", PROJECT, REGION, session=cloud, **parent)
    assert again["mode"] == "previously_published" and len(cloud.writes) == previous_writes
    second = import_google(store, "hijo", PROJECT, REGION, session=cloud, **confirmed(store, "hijo"))
    live = store.open_domain("hijo")
    assert live["domain"]["google_uid"] == second["uid"] and live["domain"]["parent_origin"] == "google"
    assert live["hierarchy"]["parent"]["id"] == "padre" and len(cloud.domains) == 2
    assert all(
        f"d={ds}" in x
        for ds in [next(d for d in cloud.datasets if "_hijo_" in d)]
        for x in second["tables"].values()
    )
    monkeypatch.setattr(
        domain_provider, "domain_context", lambda binding: {"uid": cloud.domains[binding]["uid"]}
    )
    monkeypatch.setattr(
        domain_provider,
        "discover",
        lambda binding: [
            {"kind": "source", "id": "gcp-item", "title": "Tabla", "reference": "dataset/table"}
        ],
    )
    after_sync = store.domain_action("hijo", "sync", live["domain"]["revision"])
    assert [(x["id"], x["title"]) for x in after_sync["items"] if x["origin"] == "manual"] == [
        ("otro", "hijo-dos"),
        ("compartido", "hijo"),
    ]
    assert after_sync["domain"]["google_uid"] == second["uid"] and first["uid"] != second["uid"]


def test_preview_and_exact_confirmation_precede_remote_io(workspace):
    store, cloud = workspace, Cloud()
    original = confirmed(store, "padre")
    for overrides in ({"owner_name": "Beatriz"}, {"google_domain_id": "otra-identidad"}):
        with pytest.raises(ValueError, match="digest"):
            import_google(store, "padre", PROJECT, REGION, session=cloud, **(original | overrides))
    Workflow(store.path.parent).configure(writes_enabled=False)
    with pytest.raises(ValueError, match="enable writes"):
        import_google(store, "padre", PROJECT, REGION, session=cloud, **original)
    store.domain_action("padre", "edit", 5, {"kind": "glossary", "id": "otro", "title": "Cambio"})
    with pytest.raises(ValueError, match="digest"):
        import_google(store, "padre", PROJECT, REGION, session=cloud, **original)
    assert cloud.writes == []


def test_never_adopts_foreign_resources_and_read_denial_is_not_missing(workspace):
    store, cloud = workspace, Cloud()
    args = confirmed(store, "padre")
    cloud.forbid_read = True
    with pytest.raises(CatalogError, match="403"):
        import_google(
            store, "padre", PROJECT, REGION, session=cloud, **confirmed(store, "padre", owner_name=None)
        )
    assert not cloud.writes
    with store._transaction() as conn:
        assert not conn.execute("SELECT 1 FROM google_import_receipts WHERE step LIKE 'completion-v1/%'").fetchone()
    cloud.forbid_read = False
    plan, _ = google_package(store, "padre", PROJECT, REGION, owner_name="Ana")
    resource = plan["targetDomain"]["check"]["url"].split("/v1/")[-1]
    cloud.domains[resource] = {"name": resource, "uid": "unrelated"}
    with pytest.raises(CatalogError, match="UID"):
        import_google(store, "padre", PROJECT, REGION, session=cloud, **args)
    assert not cloud.writes
    del cloud.domains[resource]
    ds = plan["dedicatedDataset"]["create"]["body"]
    cloud.datasets[ds["datasetReference"]["datasetId"]] = {**ds, "creationTime": "9000"}
    with pytest.raises(CatalogError, match="dataset"):
        import_google(store, "padre", PROJECT, REGION, session=cloud, **args)
    assert not cloud.jobs and not cloud.bindings


def test_same_row_count_with_foreign_data_prevents_assignment(workspace):
    cloud = Cloud()
    cloud.wrong_rows = True
    with pytest.raises(CatalogError, match="content"):
        import_google(workspace, "padre", PROJECT, REGION, session=cloud, **confirmed(workspace, "padre"))
    assert not cloud.bindings and not workspace.open_domain("padre")["domain"]["google_uid"]


@pytest.mark.parametrize("scenario", ["new", "conflict", "post_create_denied"])
def test_403_create_only_cannot_adopt_or_upload_without_verified_readback(workspace, scenario):
    cloud = Cloud()
    cloud.hide_missing = True
    cloud.creation_conflict = scenario == "conflict"
    cloud.forbid_read = scenario == "post_create_denied"
    args = confirmed(workspace, "padre")

    def apply():
        return import_google(workspace, "padre", PROJECT, REGION, session=cloud, **args)

    if scenario == "new":
        assert apply()["mode"] == "published" and len(cloud.domains) == 1 and len(cloud.datasets) == 1
    else:
        with pytest.raises(CatalogError, match="409" if scenario == "conflict" else "403"):
            apply()
        assert not cloud.datasets and not cloud.jobs and not cloud.bindings
        if scenario == "post_create_denied":
            previous = cloud.writes[:]
            with pytest.raises(CatalogError, match="403"):
                apply()
            assert cloud.writes == previous
    assert any(p.endswith("/dataDomains") and "validateOnly" in q for p, q in cloud.writes)
    assert sum(p.endswith("/dataDomains") and "validateOnly" not in q for p, q in cloud.writes) == 1


def test_restore_enforces_google_identity_rows_and_local_isolation(workspace, tmp_path):
    from knowledge_catalog.domain_google_restore import restore_google

    store, cloud = workspace, Cloud()
    parent = import_google(store, "padre", PROJECT, REGION, session=cloud, **confirmed(store, "padre"))
    child = import_google(store, "hijo", PROJECT, REGION, session=cloud, **confirmed(store, "hijo"))
    fresh = DomainStore(tmp_path / "other" / "domains.sqlite3")
    writes = cloud.writes[:]
    for bad in (
        parent | {"assignment_uid": child["assignment_uid"]},
        parent | {"uid": child["uid"]},
        parent | {"assignment": child["assignment"]},
        parent | {"row_sha256": child["row_sha256"]},
        parent | {"resource": child["resource"]},
    ):
        with pytest.raises((CatalogError, ValueError)):
            restore_google(fresh, bad, session=cloud)
        assert not fresh.list_domains()["domains"]
    for receipt in [child, parent]:
        result = restore_google(fresh, receipt, session=cloud)
        assert (
            result["domain"]["google_uid"] == receipt["uid"] and result["domain"]["published_revision"] == 5
        )
        for item in fresh.published_domain(receipt["domain_id"])["items"]:
            assert item["domain_id"] == receipt["domain_id"] and item["origin"] == "manual"
        with pytest.raises(ValueError, match="already exists"):
            restore_google(fresh, receipt, session=cloud)
    assert fresh.open_domain("hijo")["hierarchy"]["parent"]["id"] == "padre"
    assert cloud.writes == writes


@pytest.mark.parametrize("damage", ["quote", "sha", "cycle", "foreign-row"])
def test_restore_rejects_broken_semantic_content_atomically(workspace, tmp_path, monkeypatch, damage):
    import hashlib

    from knowledge_catalog import web_corpus
    from knowledge_catalog.domain_google_export import DOC_SCHEMA, ITEM_SCHEMA
    from knowledge_catalog.domain_google_import import rows_digest
    from knowledge_catalog.domain_google_restore import restore_google

    txt = "Control de accesibilidad documentado"
    doc = {
        "id": "web-doc",
        "url": "https://www.w3.org/WAI/example/",
        "text": txt,
        "title": "Referencia",
        "language": "es",
        "sha256": hashlib.sha256(txt.encode()).hexdigest(),
        "fetched_at": "2026-01-01T08:00:00Z",
        "passages": [{"locator": "p1", "text": txt}],
    }
    monkeypatch.setattr(web_corpus, "crawl_pages", lambda *a, **k: [doc])
    workspace.semantic.crawl_domain_documents("padre", 5, doc["url"])
    proposal = workspace.semantic.preview_semantic_changes(
        "padre",
        6,
        [
            {
                "kind": "taxonomy",
                "id": "categoria",
                "title": "Categoría",
                "description": txt,
                "source_id": "web-doc",
                "locator": "p1",
                "quote": "accesibilidad",
            }
        ],
    )
    workspace.semantic.apply_semantic_changes("padre", 6, proposal["proposal_id"])
    workspace.domain_action("padre", "review", 7)
    workspace.domain_action("padre", "publish", 8)
    cloud = Cloud()
    r = import_google(workspace, "padre", PROJECT, REGION, session=cloud, **confirmed(workspace, "padre"))
    ds = r["resource"].split("/")[-1]
    docs = cloud.tables[ds, "documents"][1]
    items = cloud.tables[ds, "items"][1]
    term = next(i for i in items if i["id"] == "categoria")
    if damage == "sha":
        docs[0]["passages"][0]["text"] = "Texto cambiado"
    elif damage == "quote":
        term["evidence"]["quote"] = "otra cita"
    elif damage == "cycle":
        term["evidence"].update(relation="broader", target_id="categoria")
    else:
        term["domain_id"] = "otro"
    # Even possession of a new checksum cannot convert an invalid graph into valid evidence.
    r["row_sha256"] = {
        "items": rows_digest(wire_row(ITEM_SCHEMA, row) for row in items),
        "documents": rows_digest(wire_row(DOC_SCHEMA, row) for row in docs),
    }
    fresh = DomainStore(tmp_path / "fresh" / "domains.sqlite3")
    with pytest.raises((CatalogError, ValueError)):
        restore_google(fresh, r, session=cloud)
    assert fresh.list_domains() == {"domains": []}
