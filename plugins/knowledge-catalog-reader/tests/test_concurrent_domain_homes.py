"""Simultaneous MCP reads must remain pinned when two Google homes reuse every editorial ID."""

import asyncio
from contextlib import asynccontextmanager
import hashlib
import json

from mcp.shared.memory import create_connected_server_and_client_session

from test_google_content import Documents, Source, snapshot, version
from test_google_witness import Document as WitnessQuery
from test_google_directory import API, CRM, DATAPLEX, binding, dataset, datasets_url, domains_url, error, group, groups_url, native, project
from google_catalog import GoogleCatalog
from main import create_server
from reader import NATIVE_URI, SCOPED_URI


DOMAIN = "research"
REVISION = 7
KEY = "record/context/claim"
SOURCE = "manual"


class Home:
    def __init__(self, project_id, number, location, status, marker):
        s = snapshot(DOMAIN, REVISION)
        stamp = hashlib.sha256(marker.encode()).hexdigest()[:24]
        native_group = group(project_id, location, DOMAIN, REVISION, stamp)
        s.update(project=project_id, project_number=number, location=location, snapshot=stamp,
                 dataset=f"kc_{DOMAIN}_r{REVISION}_{stamp[:12]}",
                 entry_group=native_group["name"], entry_group_uid=native_group["uid"])
        self.snapshot = s
        self.status, self.marker = status, marker
        self.reference = SCOPED_URI.format(**s, domain_id=DOMAIN)
        self.native_reference = NATIVE_URI.format(**s, domain_id=DOMAIN)
        self.documents = Documents(s)
        self.quote = f"{marker} evidence"
        self.documents.paragraphs = [("introduction", f"📙 {marker} introduction"), ("proof", self.quote + " ends here.")]
        self.documents.flat = "\n\n".join(t for _, t in self.documents.paragraphs)
        self.documents.sha = hashlib.sha256(self.documents.flat.encode()).hexdigest()
        rows = []
        for slug in ("claim", "topic"):
            value = [{"id": slug, "domain_id": DOMAIN, "kind": "context", "description": marker,
                      "evidence": {"source_id": SOURCE, "sha256": self.documents.sha, "locator": "proof", "quote": self.quote}}, []]
            row = version(s, value, status=status, change=None if status == "approved" else "added", key=f"record/context/{slug}")
            rows.append({**row, "category": "context", "is_context": True})
        self.content = Source(s, rows)

    def add_routes(self, api):
        s = self.snapshot
        pid, number, loc = s["project"], s["project_number"], s["location"]
        api.add(f"{CRM}/{pid}", project(pid, number))
        entry_group = group(pid, loc, DOMAIN, REVISION, s["snapshot"])
        for selector in (loc, "-"):
            api.add(groups_url(pid, selector), {"entryGroups": [entry_group]})
        api.add(datasets_url(pid), {"datasets": [dataset(pid, loc, DOMAIN, REVISION, s["snapshot"])]})
        domain = native(pid, loc, DOMAIN)
        domain["uid"] = self.marker + "-uid"
        api.add(domains_url(pid, loc), {"dataDomains": [domain]})
        api.add(DATAPLEX + "/" + domain["name"], domain)
        assignment = binding(domain, did="evidence", target=f"//storage.googleapis.com/projects/_/buckets/{pid}")
        api.add(DATAPLEX + "/" + domain["name"] + "/bindings", {"dataDomainBindings": [assignment]})


class ConcurrentGoogle(API):
    """Only Google API responses are fixtures. MCP, discovery, record selection and projection run normally."""

    def __init__(self):
        super().__init__()
        self.homes = [Home("alpha-catalog", "100000000001", "us-east1", "approved", "Amber"),
                      Home("bravo-catalog", "100000000002", "europe-west1", "pending", "Violet")]
        self.by_project = {home.snapshot["project"]: home for home in self.homes}
        self.by_number = {h.snapshot["project_number"]: h for h in self.homes}
        self.deny = set()
        self.gate = None
        self.reads = []
        for home in self.homes:
            home.add_routes(self)

    def require_overlap(self, operation):
        # Both project reads must have reached this boundary before either may return.
        self.gate = (operation, set(), asyncio.Event())

    async def get(self, url, *, params=None):
        if "/entries/record-" in url:
            number = url.split("/projects/", 1)[1].split("/", 1)[0]
            return await self.by_number[number].content.get(url, params=params)
        return await super().get(url, params=params)

    async def query(self, project, location, sql, parameters):
        home = self.by_project[project]
        assert home.snapshot["location"] == location
        operation = "document" if ".documents" in sql else "record"
        self.reads.append((project, location, operation))
        if self.gate and operation == self.gate[0]:
            _, reached, ready = self.gate
            reached.add(project)
            if reached == self.by_project.keys():
                ready.set()
            await asyncio.wait_for(ready.wait(), timeout=5)
        if (project, operation) in self.deny:
            raise error()
        provider = home.documents if operation == "document" else home.content
        if "INSTR(passage.text, @quote" in sql:
            provider = WitnessQuery(home.documents.paragraphs)
            provider.snapshot = home.snapshot
        return await provider.query(project, location, sql, parameters)


def test_simultaneous_pages_citations_records_and_documents_stay_in_their_google_home(monkeypatch):
    api = ConcurrentGoogle()
    monkeypatch.setenv("KC_READER_PROJECTS", ",".join(api.by_project))
    for name in ("KC_READER_LOCATIONS", "KC_READER_QUERY_PROJECT"):
        monkeypatch.delenv(name, raising=False)

    @asynccontextmanager
    async def connect():
        yield GoogleCatalog(api)

    async def check():
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            async def call(name, args):
                result = await client.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent

            async def follow(route, **changes):
                assert route["server"] == "knowledge-catalog-reader"
                return await call(route["tool"], {**route["arguments"], **changes})

            directory = await call("find_catalog_domains", {"query": DOMAIN})
            expected = {ref for h in api.homes for ref in (h.reference, h.native_reference)}
            assert {row["reference"] for row in directory["domains"]} == expected
            ambiguous = await call("get_domain_consumption", {"reference": "@" + DOMAIN})
            assert ambiguous["state"] == "ambiguous" and ambiguous["total"] == 4

            api.require_overlap("record")
            pages = await asyncio.gather(*(call("get_domain_consumption", {
                "reference": h.reference, "status": h.status, "origin": "google", "revision": REVISION, "limit": 1,
            }) for h in api.homes))
            for home, page in zip(api.homes, pages):
                assert page["domain"]["reference"] == home.reference and page["total"] == 2
                record, = page["records"]
                assert (record["content_key"], record["approval_status"]) == (KEY, home.status)
                assert record["source_references"][0]["sha256"] == home.documents.sha
                for route in (page["next_page"], record["read_record"], record["read_citation"], record["read_document"]):
                    assert route["arguments"]["project"] == home.snapshot["project"]
                    assert route["arguments"]["reference"] == home.reference
                    assert (route["arguments"]["status"], route["arguments"]["revision"]) == (home.status, REVISION)

            api.require_overlap("document")
            async def read_home(home, page):
                record, = page["records"]
                second, full, citation, document = await asyncio.gather(
                    follow(page["next_page"]), follow(record["read_record"]), follow(record["read_citation"]),
                    follow(record["read_document"], limit=9))
                assert second["domain"]["reference"] == home.reference
                assert [r["content_key"] for r in second["records"]] == ["record/context/topic"] and not second["next_page"]
                assert full["domain"]["reference"] == citation["domain"]["reference"] == home.reference
                assert full["value"][0]["description"] == home.marker and full["approval_status"] == home.status
                assert citation["citation"]["quote"] == home.quote
                proof = citation["document_passage"]
                assert proof["state"] == "verified" and proof["sha256"] == home.documents.sha
                assert proof["origin"] == "google_snapshot" and home.quote in proof["excerpt"]
                assert proof["document_table"].startswith(f"//bigquery.googleapis.com/projects/{home.snapshot['project']}/")
                parts, ids = [], set()
                while True:
                    assert document["domain"]["reference"] == home.reference and document["approval_status"] == home.status
                    assert document["document"]["sha256"] == home.documents.sha
                    parts.append(document["text"])
                    ids.add(document["document"]["document_id"])
                    next_page = document["next_page"]
                    if next_page is None:
                        break
                    assert next_page["arguments"]["reference"] == home.reference and next_page["arguments"]["status"] == home.status
                    document = await follow(next_page)
                assert "".join(parts) == home.documents.flat and len(parts) > 1
                assert len(ids) == 1
                return ids.pop()
            doc_ids = await asyncio.gather(*(read_home(h, p) for h, p in zip(api.homes, pages)))
            assert len(set(doc_ids)) == 2

            # A native domain with the same ID has its own UID and binding. Opening it must not fetch editorial data.
            before = len(api.reads)
            for home in api.homes:
                header, resource, tool = await asyncio.gather(client.read_resource(home.reference),
                    client.read_resource(home.native_reference),
                    call("get_domain_consumption", {"reference": home.native_reference}))
                assert json.loads(header.contents[0].text)["reference"] == home.reference
                assert json.loads(resource.contents[0].text)["reference"] == home.native_reference
                assert tool["state"] == "native_domain" and tool["uid"] == home.marker + "-uid"
                assert tool["bindings"][0]["resource"].endswith("/" + home.snapshot["project"])
            assert len(api.reads) == before

            first, second = api.homes
            requests = [p["records"][0]["read_record"]["arguments"] for p in pages]
            missing = await call("read_catalog_record", {**requests[1], "status": first.status})
            assert missing["state"] == "record_not_found" and missing["domain"]["reference"] == second.reference
            # The same source ID and different SHA exist in the other project. An absent document version
            # cannot be recovered by switching the read origin, scope, status or revision.
            original_sha = second.documents.sha
            second.documents.sha = first.documents.sha
            absent, present = await asyncio.gather(follow(pages[1]["records"][0]["read_document"]),
                                                    follow(pages[0]["records"][0]["read_document"]))
            assert absent["state"] == "pinned_version_missing" and absent["document"]["sha256"] == original_sha
            assert "text" not in absent and present["text"] == first.documents.flat
            second.documents.sha = original_sha
            api.deny.add((second.snapshot["project"], "record"))
            api.require_overlap("record")
            success, denied = await asyncio.gather(call("read_catalog_record", requests[0]),
                                                    client.call_tool("read_catalog_record", requests[1]))
            assert success["value"][0]["description"] == first.marker
            assert denied.isError and not denied.structuredContent
            message = " ".join(block.text for block in denied.content)
            assert "PERMISSION_DENIED" in message and first.marker not in message and second.marker not in message

            api.deny = {(second.snapshot["project"], "document")}
            api.require_overlap("document")
            ok, rejected = await asyncio.gather(follow(pages[0]["records"][0]["read_citation"]),
                client.call_tool("read_catalog_document", pages[1]["records"][0]["read_document"]["arguments"]))
            assert ok["document_passage"]["state"] == "verified"
            assert rejected.isError and not rejected.structuredContent and "PERMISSION_DENIED" in rejected.content[0].text

            # A forbidden directory read must not convert a native-only or other-home hit into an editorial result.
            before = len(api.reads)
            api.add(groups_url(second.snapshot["project"], second.snapshot["location"]), error())
            incomplete = await call("get_domain_consumption", {"reference": second.reference})
            assert incomplete["state"] == "discovery_incomplete" and not incomplete["choices"]
            assert not incomplete["complete"] and incomplete["diagnostics"][0]["project"] == second.snapshot["project"]
            assert len(api.reads) == before

    asyncio.run(check())
