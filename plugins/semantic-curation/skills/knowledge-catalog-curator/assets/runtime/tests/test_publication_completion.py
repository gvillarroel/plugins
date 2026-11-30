"""The Google table metadata becomes visible only after one whole revision has been verified."""

import base64
import hashlib
import json

import pytest
from test_domain_google_import import PROJECT, REGION, Reply
from test_domain_storage import workspace as workspace

from knowledge_catalog import domain_google_completion as completion
from knowledge_catalog.domain_google_group import GoogleGroupImport
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domains import DomainStore
from knowledge_catalog.gcp import CatalogError


def setup(store, mode, cloud):
    store.request_domain("topic", "Topic", project=PROJECT, location=REGION)
    store.domain_action("topic", "add", 1, {"kind": "glossary", "id": "term", "title": "Pending term"})
    args = dict(expected_revision=2, scope_mode=mode, session=cloud, native_entries=True,
                owner_name="Owner" if mode == "data_domain" else None)
    plan = import_google(store, "topic", **args)
    return plan, {**args, "confirmation": plan["confirmation"]}


def marker_post(method, kwargs):
    return method == "POST" and kwargs.get("json", {}).get("tableReference", {}).get("tableId") == completion.TABLE


@pytest.mark.parametrize("mode", ["entry_group", "data_domain"])
def test_metadata_only_marker_is_last_google_write_and_restores_its_record(workspace, tmp_path, mode, monkeypatch):
    store, _, cloud = workspace
    plan, args = setup(store, mode, cloud)
    published_at = []
    actual = cloud.request
    def monitor(method, url, **kwargs):
        if marker_post(method, kwargs):
            assert not published_at
            dataset = kwargs["json"]["tableReference"]["datasetId"]
            assert cloud.datasets[dataset]["labels"]["kc_completion"] == "v1"
            assert ("topic", "2") in {(r["labels"].get("kc_domain"), r["labels"].get("kc_revision"))
                                      for r in cloud.catalog.resources.values() if r.get("labels", {}).get("kc_completion") == "v1"}
            with store._transaction() as conn:
                assert not conn.execute("SELECT 1 FROM google_import_receipts WHERE step LIKE 'complete/%'").fetchone()
            published_at.append(len(cloud.calls))
        return actual(method, url, **kwargs)
    monkeypatch.setattr(cloud, "request", monitor)
    result = import_google(store, "topic", **args)
    assert result["revision"] == 2 and result["completion_protocol"] == "v1"
    assert all(method == "GET" for method, path in cloud.calls[published_at[0] + 1:])
    table, rows = cloud.tables[result["resource"].rsplit("/", 1)[1], completion.TABLE]
    raw = table["description"].encode()
    manifest = json.loads(raw)
    assert table["labels"]["kc_manifest"] == base64.b32encode(hashlib.sha256(raw).digest()).decode().rstrip("=").lower()
    assert result["completion"] == {"protocol": "kc-publication-v1", "table": result["resource"] + "/tables/publication_receipt_v1",
                                    "sha256": hashlib.sha256(raw).hexdigest()}
    assert rows == [] and table["numRows"] == "0" and table["schema"] == completion.SCHEMA
    assert manifest["confirmation"] == plan["confirmation"] and manifest["scope_mode"] == mode
    assert manifest["counts"] == result["counts"] and manifest["row_sha256"] == result["row_sha256"]
    assert manifest["ledger"] == result["resource"] + "/tables/editorial_content_v1"
    assert manifest["native_entries"]["entry_group_uid"] == result["native_entries"]["entry_group_uid"]
    target = DomainStore(tmp_path / "restored" / "workspace.db")
    assert restore_google(target, result, session=cloud)["domain"]["revision"] == 2
    assert target.open_domain("topic")["domain"]["storage"]["state"] == "at_google_revision"
    assert import_google(store, "topic", **args) == {**result, "mode": "previously_published"}


@pytest.mark.parametrize("mode", ["entry_group", "data_domain"])
def test_lost_local_commit_recovers_by_reads_after_a_new_edit(workspace, monkeypatch, mode):
    store, api, cloud = workspace
    _, args = setup(store, mode, cloud)
    with monkeypatch.context() as broken:
        def crash(*_):
            raise RuntimeError("client stopped after the remote marker")
        broken.setattr(completion, "record", crash)
        with pytest.raises(RuntimeError, match="remote marker"):
            import_google(store, "topic", **args)
    assert api["open_domain"]("topic")["domain"]["storage"]["google_revision"] is None
    store.domain_action("topic", "add", 2, {"kind": "glossary", "id": "later", "title": "Later pending term"})
    calls = len(cloud.calls)
    recovered = import_google(DomainStore(store.path), "topic", **args)
    assert recovered["revision"] == 2 and recovered["mode"] == "previously_published"
    assert cloud.calls[calls:] and all(method == "GET" for method, path in cloud.calls[calls:])
    header = api["open_domain"]("topic")["domain"]
    assert header["storage"]["state"] == "local_ahead" and header["storage"]["google_revision"] == 2
    assert header["revision"] == (4 if mode == "data_domain" else 3)
    assert api["review_domain_content"]("topic", header["revision"], status="pending")["total"] == 2


def test_missing_marker_after_material_verification_cannot_publish_stale_request(workspace, monkeypatch):
    store, api, cloud = workspace
    _, args = setup(store, "entry_group", cloud)
    actual = cloud.request
    def deny(method, url, **kwargs):
        return Reply({}, 403) if marker_post(method, kwargs) else actual(method, url, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(cloud, "request", deny)
        with pytest.raises(CatalogError, match="403"):
            import_google(store, "topic", **args)
    assert api["open_domain"]("topic")["domain"]["storage"]["google_revision"] is None
    store.domain_action("topic", "update", 2, {"description": "Newer revision"})
    calls = len(cloud.calls)
    with pytest.raises(ValueError, match="revision changed"):
        import_google(store, "topic", **args)
    assert all(method == "GET" for method, _ in cloud.calls[calls:])
    assert all(name != completion.TABLE for dataset, name in cloud.tables)


def test_partial_and_completed_legacy_receipts_resume_without_relabeling(workspace, monkeypatch):
    store, _, cloud = workspace
    with monkeypatch.context() as legacy:
        legacy.setattr(completion, "planned", lambda *args: False)
        old, args = setup(store, "entry_group", cloud)
        def stop_after_group(self):
            raise RuntimeError("interrupted legacy upload")
        legacy.setattr(GoogleGroupImport, "ensure_dataset", stop_after_group)
        with pytest.raises(RuntimeError, match="legacy upload"):
            import_google(store, "topic", **args)
    assert "completion_marker" not in old
    resumed = import_google(store, "topic", **args)
    assert "completion" not in resumed and "completion_protocol" not in resumed
    assert all(name != completion.TABLE for dataset, name in cloud.tables)
    assert old == import_google(store, "topic", **{k: v for k, v in args.items() if k != "confirmation"})
    store.domain_action("topic", "update", 2, {"description": "New revision"})
    newest = import_google(store, "topic", scope_mode="entry_group", expected_revision=3)
    assert newest["completion_marker"]["protocol"] == "kc-publication-v1"


@pytest.mark.parametrize("damage", ["metadata", "missing", "labels", "omitted_protocol"])
def test_public_restore_rejects_missing_or_substituted_marker(workspace, tmp_path, damage):
    store, _, cloud = workspace
    _, args = setup(store, "entry_group", cloud)
    receipt = import_google(store, "topic", **args)
    ds = receipt["dataset"]
    if damage == "metadata":
        cloud.tables[ds, completion.TABLE][0]["description"] = '{"domain_id":"other"}'
    elif damage == "missing":
        del cloud.tables[ds, completion.TABLE]
    elif damage == "labels":
        cloud.tables[ds, completion.TABLE][0]["labels"]["kc_manifest"] = "a" * 52
    else:
        del receipt["completion_protocol"], receipt["completion"]
    target = DomainStore(tmp_path / "scratch" / "domains.db")
    with pytest.raises(CatalogError):
        restore_google(target, receipt, session=cloud)
    assert target.list_domains()["domains"] == []


def test_reused_formal_dataset_is_reserved_for_one_plan_before_remote_writes(workspace):
    store, _, cloud = workspace
    store.request_domain("bound", "Bound", project=PROJECT, location=REGION)
    # The first formal publication binds the Google UID; both following plans share an immutable physical dataset.
    initial = import_google(store, "bound", owner_name="Owner")
    import_google(store, "bound", confirmation=initial["confirmation"], owner_name="Owner", session=cloud)
    simple = import_google(store, "bound", expected_revision=2)
    import_google(store, "bound", expected_revision=2, confirmation=simple["confirmation"], session=cloud)
    extended = import_google(store, "bound", expected_revision=2, native_entries=True)
    assert extended["gates"]["completionConflict"]["original_confirmation"] == simple["confirmation"]
    before = list(cloud.calls)
    with pytest.raises(ValueError, match="different publication confirmation"):
        import_google(store, "bound", expected_revision=2, native_entries=True, confirmation=extended["confirmation"], session=cloud)
    assert cloud.calls == before
