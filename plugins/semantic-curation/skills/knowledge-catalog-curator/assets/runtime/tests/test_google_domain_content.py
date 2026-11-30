"""Exercise Google-backed reports and reads with independent cloud and workspace data."""

import argparse
import asyncio
import base64
import io
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from mcp.shared.memory import create_connected_server_and_client_session
from pypdf import PdfReader
from test_content_approval import approve
from test_domain_google_entries import Catalog
from test_domain_google_import import Cloud, PROJECT, REGION, Reply, confirmed

from knowledge_catalog import domain_cli, domain_provider
from knowledge_catalog.domain_google_import import import_google
from knowledge_catalog.domain_google_query import domain_report_from_source, read_google_domain_content
from knowledge_catalog.domain_google_restore import restore_google
from knowledge_catalog.domain_scans import read_google_data_scans
from knowledge_catalog.domain_server import domain_tools, make_mcp
from knowledge_catalog.domains import DomainStore, domain_path
from knowledge_catalog.gcp import CatalogError
from knowledge_catalog.workflow import Workflow


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    store = DomainStore(domain_path(tmp_path))
    Workflow(store.path.parent).configure(project=PROJECT, location=REGION, allowed_projects=[PROJECT], writes_enabled=True)
    cloud = Cloud()
    monkeypatch.setattr(domain_provider, "google_session", lambda project: cloud)
    receipts = {}
    for domain in ("alpha", "beta"):
        store.request_domain(domain, domain.title(), description=f"Scope for {domain}.")
        term = {"kind": "glossary", "id": "shared", "title": "Shared term"}
        store.domain_action(domain, "add", 1, {**term, "description": f"Approved {domain} definition."})
        store.domain_action(domain, "add", 2, {**term, "id": "removed", "description": f"Obsolete {domain} definition."})
        approve(store, domain, 3, baseline=True)
        store.domain_action(domain, "edit", 4, {**term, "description": f"Proposed {domain} definition."})
        store.domain_action(domain, "remove", 5, {"kind": "glossary", "id": "removed"})
        store.domain_action(domain, "add", 6, {**term, "id": "new", "description": f"New {domain} definition."})
        receipts[domain] = import_google(store, domain, PROJECT, REGION, session=cloud, **confirmed(store, domain))
    # Edit the same key after the remote revision has been sealed.
    store.domain_action("alpha", "edit", store.open_domain("alpha")["domain"]["revision"],
                        {**term, "description": "Local unpublished change."})
    return store, cloud, receipts


def test_scan_of_published_table_uses_registered_scope_and_does_not_fetch_editorial_rows(catalog):
    store, cloud, receipts = catalog
    targets = []
    class Records:
        def request(self, method, url, **args):
            assert method == "GET"
            if url.endswith("/dataScans"):
                targets.append(args["params"]["filter"])
                return Reply({})
            assert not url.endswith("/data")
            return cloud.request(method, url, **args)

    for domain in ("alpha", "beta"):
        revision = receipts[domain]["revision"]
        expected = receipts[domain]["resource"] + "/tables/editorial_content_v1"
        page = read_google_data_scans(store, domain, revision, session=Records())
        assert page["scans"] == [] and page["source_resource"] == expected and expected in targets[-1]
        assert page["target_kind"] == "editorial_snapshot_table" and page["revision"] == revision
    assert targets[0] != targets[1]
    with pytest.raises(ValueError, match="No Google approval snapshot"):
        read_google_data_scans(store, "alpha", 99, session=Records())
    dataset = receipts["alpha"]["resource"].split("/")[-1]
    cloud.datasets[dataset]["labels"]["kc_domain"] = "beta"
    with pytest.raises(CatalogError, match="identity does not match"):
        read_google_data_scans(store, "alpha", receipts["alpha"]["revision"], session=Records())
    assert len(targets) == 2


def test_google_queries_filter_domain_approval_and_both_sides_of_changes(catalog):
    store, cloud, receipts = catalog
    read = domain_tools(store)["read_google_domain_content"]
    assert domain_tools(store)["open_domain"]("alpha")["domain"]["google_snapshot_revision"] == 7
    alpha = read("alpha", status="approved", kind="definition")
    assert alpha["revision"] == 7 and alpha["total"] == 2
    assert alpha["local_revision"] == 9 and alpha["newer_local_revision"] is True
    assert alpha["scope_mode"] == "data_domain" and alpha["assignment"] == receipts["alpha"]["assignment"]
    assert {r["description"] for r in alpha["rows"]} == {"Approved alpha definition.", "Obsolete alpha definition."}
    assert all("value" not in r and "value_json" not in r for r in alpha["rows"])
    beta = read("beta", status="pending", change="added", kind="glossary", include_values=True)
    assert beta["total"] == 1 and beta["rows"][0]["value"][0]["description"] == "New beta definition."
    assert beta["dataset"] != alpha["dataset"]
    key = "record/glossary/shared"
    first = read("alpha", 7, content_key=key, limit=1, include_values=True)
    second = read("alpha", 7, content_key=key, limit=1, offset=first["next_offset"], include_values=True)
    assert first["total"] == second["total"] == 2 and second["next_offset"] is None
    assert first["rows"][0]["value"][0]["description"] == "Approved alpha definition."
    assert second["rows"][0]["value"][0]["description"] == "Proposed alpha definition."
    assert second["rows"][0]["change"] == "modified"
    deleted = read("alpha", 7, status="pending", change="deleted", include_values=True)
    assert deleted["total"] == 1 and deleted["rows"][0]["value"] is None
    assert deleted["rows"][0]["content_key"] == "record/glossary/removed"
    assert not read("alpha", 7, kind="source")["rows"]
    with pytest.raises(ValueError, match="selected domain"):
        read("alpha", 7, receipts["beta"])
    with pytest.raises(ValueError, match="revision"):
        read("alpha", 2, receipts["alpha"])
    with pytest.raises(ValueError, match="revision"):
        read("alpha", 10)
    with pytest.raises(ValueError, match="predates"):
        read("alpha", receipt={**receipts["alpha"], "confirmation": "", "editorial_content_version": None})
    cloud.wrong_rows = True
    with pytest.raises(CatalogError):
        read("alpha", status="pending")


def test_report_and_cli_use_selected_cloud_revision_or_fail_without_output(catalog, tmp_path):
    store, cloud, receipts = catalog
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", default=tmp_path)
    domain_cli.arguments(parser.add_subparsers())
    query = domain_cli.run(parser.parse_args(["domains", "read-google-content", "alpha", "--status", "pending",
                                              "--change", "modified", "--include-values"]))
    assert query["rows"][0]["description"] == "Proposed alpha definition."
    output = tmp_path / "alpha.pdf"
    args = parser.parse_args(["domains", "report", "alpha", "--output", str(output), "--source", "google",
                              "--approval-filter", "pending_changes", "--expected-revision", "7"])
    result = domain_cli.run(args)
    assert result["revision"] == 7 and result["google_snapshot"]["dataset"] == receipts["alpha"]["resource"]
    exported = PdfReader(output)
    assert exported.metadata.subject == query["dataset"] + "/tables/" + query["table"]
    assert all("GOOGLE KNOWLEDGE CATALOG" in page.extract_text() for page in exported.pages)
    pdf = " ".join(page.extract_text() for page in exported.pages)
    assert "Proposed alpha definition." in pdf and "New alpha definition." in pdf
    assert "beta definition" not in pdf and "Local unpublished" not in pdf
    data, meta = domain_report_from_source(store, "alpha", source="google", approval_filter="approved", session=cloud)
    approved_file = PdfReader(io.BytesIO(data))
    assert approved_file.metadata.subject == exported.metadata.subject
    for edition in (approved_file, exported):
        opening = edition.pages[0]
        assert "Google BigQuery editorial ledger" in opening.extract_text() and REGION in opening.extract_text()
        destinations = [annotation.get_object().get("/A", {}).get("/URI", "") for annotation in opening.get("/Annots", [])]
        links = [urlsplit(url) for url in destinations if url.startswith("https://console.cloud.google.com/bigquery?")]
        assert len(links) == 1
        selected = parse_qs(links[0].query)
        assert selected["p"] == [meta["google_snapshot"]["project"]]
        assert selected["d"] == [meta["google_snapshot"]["dataset"].rsplit("/", 1)[-1]]
        assert selected["t"] == [meta["google_snapshot"]["table"]]
    assert all("GOOGLE KNOWLEDGE CATALOG" in page.extract_text() for page in approved_file.pages)
    approved = " ".join(page.extract_text() for page in approved_file.pages)
    assert "Approved alpha definition." in approved and "Proposed alpha definition." not in approved
    assert meta["source"] == "google" and meta["approval_filter"] == "approved"
    assert store.open_domain("alpha")["domain"]["revision"] == 9
    cloud.forbid_read = True
    args.output = tmp_path / "unreadable.pdf"
    with pytest.raises(CatalogError, match="403"):
        domain_cli.run(args)
    assert not args.output.exists()


@pytest.mark.parametrize("source", ["workspace", "google"])
def test_report_mcp_identifies_the_export_origin_for_each_edition_and_the_glossary(catalog, source):
    store, cloud, _ = catalog
    current = store.open_domain("alpha")["domain"]["revision"]
    old_url, new_url = "https://example.org/alpha/v1", "https://example.org/alpha/v2"
    guide = {"kind": "source", "id": "guide", "title": "Reference guide", "reference": old_url}
    store.domain_action("alpha", "add", current, guide)
    approve(store, "alpha", current + 1, keys=["record/source/guide"])
    store.domain_action("alpha", "edit", current + 2, {**guide, "reference": new_url})
    receipt = import_google(store, "alpha", PROJECT, REGION, session=cloud, **confirmed(store, "alpha"))
    revision = receipt["revision"] if source == "google" else store.open_domain("alpha")["domain"]["revision"]
    args = {"domain_id": "alpha", "expected_revision": revision, "source": source}
    label, other = ("Google BigQuery editorial ledger", "Editorial workspace") if source == "google" else (
        "Editorial workspace", "Google BigQuery editorial ledger")
    async def run():
        async with create_connected_server_and_client_session(make_mcp(store)) as client:
            async def download(**options):
                response = await client.call_tool("export_domain_report", {**args, **options})
                assert not response.isError, response.content
                metadata = response.structuredContent
                assert (metadata["source"], metadata["revision"]) == (source, revision)
                if source == "google":
                    assert metadata["google_snapshot"]["dataset"] == receipt["resource"]
                else:
                    assert "google_snapshot" not in metadata
                return io.BytesIO(base64.b64decode(response.meta["content_base64"], validate=True))
            for format in ("pdf", "pdf_with_specimens"):
                for mode in ("approved", "pending_changes", "all"):
                    pdf = PdfReader(await download(format=format, approval_filter=mode))
                    opening = pdf.pages[0].extract_text()
                    assert opening.count(label) == 1 and other not in opening
                    # The export origin and the underlying evidence links answer different questions.
                    urls = {a.get_object().get("/A", {}).get("/URI") for page in pdf.pages for a in page.get("/Annots", [])}
                    assert (old_url in urls) == (mode in {"approved", "pending_changes"})
                    assert (new_url in urls) == (mode in {"all", "pending_changes"})
            with ZipFile(await download(format="glossary_zip")) as archive:
                assert "glossary/supporting-passages.json" in archive.namelist()
    asyncio.run(run())


def test_native_entry_group_and_dataset_verify_together_after_restore(tmp_path):
    # Join the existing HTTP fixtures at the same routing boundary as the Google APIs.
    catalog = Catalog()

    class GroupCloud(Cloud):
        def request(self, method, url, **kwargs):
            if urlsplit(url).hostname == "bigquery.googleapis.com":
                return super().request(method, url, **kwargs)
            step = dict(method=method, url=url, body=kwargs.get("json"))
            resource = catalog.request(self, step, missing=True)
            return Reply(resource or {}, 200 if resource is not None else 404)

    session = GroupCloud()
    store = DomainStore(tmp_path / "workspace.db")
    project = "my-project"
    Workflow(store.path.parent).configure(project=project, location=REGION, allowed_projects=[project], writes_enabled=True)
    updated = {}
    for domain in ("alpha", "beta"):
        store.request_domain(domain, domain.title(), description=f"Scope for {domain}.")
        store.domain_action(domain, "add", 1, {"kind":"glossary", "id":"shared", "title":"Shared term",
                            "description":f"Definition for {domain}."})
        plan = import_google(store, domain, project, REGION, scope_mode="entry_group")
        updated[domain] = import_google(store, domain, project, REGION, scope_mode="entry_group",
                                       confirmation=plan["confirmation"], session=session)
    restored = DomainStore(tmp_path / "clean.db")
    restore_google(restored, updated["alpha"], session=session)
    assert not restored.open_domain("alpha")["domain"]["binding"]
    args = dict(status="pending", kind="glossary", session=session)
    page = read_google_domain_content(restored, "alpha", **args)
    assert len(page["rows"]) == 1 and page["rows"][0]["description"] == "Definition for alpha."
    assert page["entry_group_uid"] == updated["alpha"]["entry_group_uid"]
    assert page["catalog_index"]["verified_counts"] == {"pending":2, "approved":0}
    entry = page["rows"][0]["catalog_entry"]
    assert entry.startswith(page["catalog_index"]["entry_group"] + "/entries/")
    with pytest.raises(ValueError, match="selected domain"):
        read_google_domain_content(restored, "alpha", receipt=updated["beta"], **args)
    no_registration = DomainStore(tmp_path / "other.db")
    no_registration.request_domain("alpha", "Unrelated workspace")
    with pytest.raises(ValueError, match="not registered"):
        read_google_domain_content(no_registration, "alpha", receipt=updated["alpha"], **args)
    pdf, info = domain_report_from_source(restored, "alpha", approval_filter="pending_changes", source="google", session=session)
    assert info["google_snapshot"]["catalog_index"] == page["catalog_index"]
    assert "Definition for alpha." in " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    draft, draft_info = domain_report_from_source(restored, "alpha", approval_filter="all", source="google", session=session)
    assert draft != pdf and draft_info["approval_filter"] == "all" and not draft_info["approval_filtered"]
    assert draft_info["google_snapshot"]["catalog_index"] == page["catalog_index"]
    reader = PdfReader(io.BytesIO(draft))
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert reader.outline[0].title == "Domain context" and "Includes pending" in text and "Definition for alpha." in text
    assert "Google BigQuery editorial ledger" in text and "Definition for beta." not in text
    # The other domain remains readable when an entry in this group is modified independently.
    catalog.resources[entry]["entrySource"]["displayName"] = "Incorrect native data"
    with pytest.raises(CatalogError, match="differs"):
        read_google_domain_content(restored, "alpha", **args)
    assert read_google_domain_content(store, "beta", **args)["rows"][0]["description"] == "Definition for beta."
