import hashlib
import json
from email import policy
from email.parser import BytesParser
from zipfile import ZipFile

import pytest

from knowledge_catalog import web_corpus
from knowledge_catalog.domain_google_export import export_google
from knowledge_catalog.domains import DomainStore


def test_importable_google_export_contains_only_its_domain_and_cited_versions(tmp_path, monkeypatch):
    store = DomainStore(tmp_path / "workspace" / "domains.sqlite")
    store.request_domain("padre", "Padre")
    store.request_domain("hijo", "Hijo", parent_id="padre")
    store.domain_action(
        "padre", "add", 1, {"kind": "glossary", "id": "exclusivo", "title": "Exclusivo del padre"}
    )

    def page(text):
        return {
            "id": "web-doc",
            "title": "Texto",
            "text": text,
            "passages": [{"text": text, "locator": "p1"}],
            "sha256": hashlib.sha256(text.encode()).hexdigest(),
            "url": "https://www.w3.org/WAI/example/",
            "language": "es",
            "fetched_at": "2026-10-01T12:00:00Z",
        }

    first = page("La página tiene semántica.")
    current = [first]
    monkeypatch.setattr(web_corpus, "crawl_pages", lambda *a, **k: current)
    store.semantic.crawl_domain_documents("hijo", 1, first["url"])
    proposal = store.semantic.preview_semantic_changes(
        "hijo",
        2,
        [
            {
                "kind": "glossary",
                "id": "semantica",
                "title": "Semántica",
                "description": "Significado",
                "source_id": "web-doc",
                "locator": "p1",
                "quote": "semántica",
            }
        ],
    )
    store.semantic.apply_semantic_changes("hijo", 2, proposal["proposal_id"])
    current[:] = [page("El significado de un texto.")]
    store.semantic.crawl_domain_documents("hijo", 3, first["url"])
    result = export_google(store, "hijo", "sample-project", "us-central1", tmp_path / "result.zip")
    assert result["document_versions"] == 2 and not any(result["gates"].values())
    with ZipFile(result["file"]) as archive:
        assert archive.read("README.md").decode().startswith("# Import a domain revision into Google Cloud")
        plan = json.loads(archive.read("plan.json"))
        assert plan["targetDomain"]["createIfMissing"]["body"]["parentDataDomain"].endswith(
            "/dataDomains/padre"
        )
        assert (
            plan["dataDomainBinding"]["resource"]
            == f"//bigquery.googleapis.com/projects/sample-project/datasets/{result['proposed_dataset']}"
        )
        assert plan["dataDomainBinding"]["validate"]["url"].endswith("validateOnly=true")
        loaded = {}
        for table in ("items", "documents"):
            step = plan["tables"][table]["load"]
            mime = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {step['contentType']}\r\nMIME-Version: 1.0\r\n\r\n".encode()
                + archive.read(step["bodyFile"])
            )
            config, body = list(mime.iter_parts())
            load = json.loads(config.get_payload(decode=True))["configuration"]["load"]
            raw = body.get_payload(decode=True)
            assert raw == archive.read(table + ".ndjson")
            loaded[table] = [json.loads(line) for line in raw.splitlines()]
            assert load["schema"]["fields"] == json.loads(archive.read(table + ".schema.json"))
            assert load["destinationTable"]["datasetId"] == result["proposed_dataset"]
            assert (
                load["writeDisposition"] == "WRITE_EMPTY" and load["sourceFormat"] == "NEWLINE_DELIMITED_JSON"
            )
            assert len(loaded[table]) == plan["tables"][table]["rows"]
            for row in loaded[table]:
                assert row["domain_id"] == "hijo" and row["revision"] == 4
                check_schema(row, load["schema"]["fields"])
        ev = next(row["evidence"] for row in loaded["items"] if row["kind"] == "glossary")
        doc = next(row for row in loaded["documents"] if row["sha256"] == ev["sha256"])
        assert not doc["current"] and ev["quote"] in doc["passages"][0]["text"]
        assert all(row["id"] != "exclusivo" for row in loaded["items"])
    with pytest.raises(FileExistsError):
        export_google(store, "hijo", "sample-project", "us-central1", tmp_path / "result.zip")
    with pytest.raises(ValueError):
        export_google(store, "hijo", "sample-project/invalid", "us-central1", tmp_path / "wrong.zip")
    assert not (tmp_path / "wrong.zip").exists()


def check_schema(row, schema):
    types = {"STRING": str, "INTEGER": int, "BOOLEAN": bool, "TIMESTAMP": str}
    assert set(row) <= {f["name"] for f in schema}
    for f in schema:
        value = row.get(f["name"])
        if value is None:
            assert f["mode"] == "NULLABLE"
        elif f["type"] == "RECORD":
            for nested in value if f["mode"] == "REPEATED" else [value]:
                check_schema(nested, f["fields"])
        else:
            assert type(value) is types[f["type"]]
