import asyncio
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from mcp.server.fastmcp import FastMCP

from knowledge_catalog import domain_skill_library as library


def test_native_resources_and_tool_read_identical_nested_documents():
    async def run():
        server = FastMCP("skills")
        library.register_skill_resources(server)
        resources = {str(resource.uri) for resource in await server.list_resources()}
        index = json.loads(list(await server.read_resource(library.INDEX_URI))[0].content)
        assert index["skills"] and all(row["guide_uri"] in resources for row in index["skills"])
        selected = "kc-extract-ontologies"
        files = library.read_skill_files(selected)
        target = next(path for path in files if path.startswith("references/") and path.endswith(".md"))
        uri = library._uri(selected, target)
        original = files[target].decode("utf-8-sig")
        assert list(await server.read_resource(uri))[0].content == original
        _, data = await server.call_tool(
            "read_catalog_skill", {"name": selected, "path": target, "limit": 25}
        )
        assert data["next_offset"] == 25 and data["text"] == original[:25]
        _, rest = await server.call_tool(
            "read_catalog_skill", {"name": selected, "path": target, "offset": 25}
        )
        assert rest["text"] == original[25:8025]
        for invalid in (
            "../skill-copies.json",
            "/SKILL.md",
            "kc-pdf/../SKILL.md",
            "C:\\SKILL.md",
            "..%2Fsecret",
        ):
            with pytest.raises(ValueError):
                library._read_document(selected, invalid)
        with pytest.raises(ValueError):
            library.read_skill_files("../kc-pdf")

    asyncio.run(run())


def test_packaged_index_matches_all_guides():
    with ZipFile(library.ARCHIVE) as archive:
        assert archive.testzip() is None
        manifest = json.loads(archive.read("skill-copies.json"))
        assert {entry["name"] for entry in manifest["skills"]} == {
            "kc-knowledge-catalog-curator", "kc-knowledge-catalog-domains", "kc-discover-assets",
            "kc-curate-context", "kc-curate-semantic-model", "kc-extract-ontologies",
            "kc-extract-with-ontology", "kc-colorsets", "kc-diagram-composition", "kc-pdf",
            "kc-google-drive", "kc-gws-shared",
        }
        assert not any("/assets/runtime/" in path for path in archive.namelist())
        for entry in manifest["skills"]:
            name = entry["name"]
            files = library.read_skill_files(name)
            assert f"name: {name}" in files["SKILL.md"].decode("utf-8-sig")
            assert not any("__pycache__" in Path(key).parts for key in files)


def test_shipped_capability_guide_names_callable_google_reads(tmp_path):
    from knowledge_catalog.domain_server import make_mcp
    from knowledge_catalog.domains import DomainStore

    async def check():
        server = make_mcp(DomainStore(tmp_path / "domains.sqlite3"))
        tools = {tool.name: tool for tool in await server.list_tools()}
        _, inventory = await server.call_tool("catalog_capabilities", {})
        advertised = {
            value for row in inventory["capabilities"] for key, value in row.items()
            if key.endswith("_read_tool") or key == "read_tool"
        }
        entry = library.read_skill_files("kc-knowledge-catalog-domains")["SKILL.md"].decode()
        guide = library.read_skill_files("kc-knowledge-catalog-curator")["references/domain-skills.md"].decode()
        required = {"read_google_data_scans", "read_google_glossary", "read_google_data_product", "read_google_lineage"}
        for name in advertised | required:
            assert name in tools and tools[name].annotations.readOnlyHint is True
            assert f"`{name}`" in entry and f"`{name}`" in guide

    asyncio.run(check())


def test_guide_and_tool_read_edited_content_from_new_archive(tmp_path, monkeypatch):
    archive = tmp_path / "skill_copies.zip"
    monkeypatch.setattr(library, "ARCHIVE", archive)
    name, relative = "kc-example", "references/scope.md"

    def repack(text):
        with ZipFile(archive, "w") as out:
            out.writestr("skill-copies.json", json.dumps({"schema_version": 1, "skills": [{"name": name}]}))
            out.writestr(f"skills/{name}/SKILL.md", "[Scope](references/scope.md)")
            out.writestr(f"skills/{name}/{relative}", text)

    async def run():
        repack("Initial scope")
        server = FastMCP("skills")
        library.register_skill_resources(server)
        ref = library._uri(name, relative)
        assert list(await server.read_resource(ref))[0].content == "Initial scope"
        repack("Revised scope")
        result = await server.call_tool("read_catalog_skill", {"name": name, "path": relative})
        assert result[1]["text"] == list(await server.read_resource(ref))[0].content == "Revised scope"

    asyncio.run(run())
