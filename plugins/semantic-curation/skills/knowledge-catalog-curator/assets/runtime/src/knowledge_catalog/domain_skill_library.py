"""Read the versioned, plugin-owned skill library as offline documents and assets."""

import json
import re
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Annotated, Any
from urllib.parse import quote
from zipfile import ZipFile

from mcp.server.fastmcp.resources import FunctionResource
from mcp.types import ToolAnnotations
from pydantic import Field

ARCHIVE = Path(__file__).with_name("skill_copies.zip")
INDEX_URI = "kc://skills/index"
TEXT_SUFFIXES = {
    ".md",
    ".txt",
    ".toml",
    ".ini",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".ttl",
    ".rq",
    ".sparql",
    ".sql",
    ".py",
    ".sh",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".ps1",
    ".css",
    ".html",
    ".svg",
    ".xml",
    ".j2",
}


def _prefix(name):
    if not isinstance(name, str) or not re.fullmatch(r"kc-[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("Invalid Knowledge Catalog skill name.")
    return f"skills/{name}/"


def _path(path):
    if (
        not isinstance(path, str)
        or not path
        or "\\" in path
        or ":" in path
        or any(part in {"", ".", ".."} for part in path.split("/"))
    ):
        raise ValueError("Invalid skill document path.")
    return path


def read_skill_files(name: str) -> dict[str, bytes]:
    """Return all files in one independent copy, including scripts and binary assets as bytes."""
    prefix = _prefix(name)
    with ZipFile(ARCHIVE) as archive:
        result = {
            _path(key[len(prefix) :]): archive.read(key)
            for key in archive.namelist()
            if key.startswith(prefix)
        }
    if "SKILL.md" not in result:
        raise ValueError(f"Unknown Knowledge Catalog skill: {name}.")
    return result


def _uri(name, path):
    return f"kc://skills/{name}/{quote(path, safe='/')}"


def _is_document(path):
    file = PurePosixPath(path)
    return file.suffix.lower() in TEXT_SUFFIXES or file.name.upper() in {
        "LICENSE",
        "NOTICE",
        "COPYING",
        "README",
    }


def _read_document(name, path):
    key = _prefix(name) + _path(path)
    if not _is_document(path):
        raise ValueError("This skill asset is not a text document.")
    with ZipFile(ARCHIVE) as archive:
        try:
            return archive.read(key).decode("utf-8-sig")
        except KeyError as error:
            raise ValueError("Unknown Knowledge Catalog skill document.") from error


def _mime(path):
    return {".md": "text/markdown", ".json": "application/json"}.get(PurePosixPath(path).suffix, "text/plain")


def _catalog():
    with ZipFile(ARCHIVE) as archive:
        manifest = json.loads(archive.read("skill-copies.json"))
        members = archive.namelist()
    result = []
    for entry in manifest["skills"]:
        name = entry["name"]
        prefix = _prefix(name)
        documents = sorted(
            _path(k[len(prefix) :]) for k in members if k.startswith(prefix) and _is_document(k)
        )
        result.append(
            (dict(entry, guide_uri=_uri(name, "SKILL.md"), files_uri=_uri(name, "index")), documents)
        )
    return result


def register_skill_resources(mcp):
    """Use exact per-file resource URIs so nested relative links survive standard URI resolution."""
    catalog = _catalog()
    index = {"schema_version": 1, "skills": [entry for entry, _ in catalog]}
    document_indexes = {}
    for entry, paths in catalog:
        name = entry["name"]
        document_indexes[name] = {
            "skill": name,
            "documents": [{"path": path, "uri": _uri(name, path)} for path in paths],
        }

    @mcp.tool(
        title="Read Knowledge Catalog skill instructions",
        annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False),
    )
    def read_catalog_skill(
        name: str | None = None,
        path: str = "SKILL.md",
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=32000)] = 8000,
    ) -> dict[str, Any]:
        """List the plugin's editable skills, or read one local guide or reference as paged text.

        Omit name for the catalog. Supply name with path="index" for its list of documents.
        Text offsets and limits count characters. Continue with next_offset to read the next page.
        """
        if name is None:
            if path != "SKILL.md":
                raise ValueError("Select a skill before requesting a document.")
            return index
        if name not in document_indexes:
            raise ValueError("Unknown Knowledge Catalog skill.")
        if path == "index":
            return document_indexes[name]
        text = _read_document(name, path)
        if offset > len(text):
            raise ValueError("The offset exceeds the document length.")
        end = min(len(text), offset + limit)
        return {
            "name": name,
            "path": path,
            "uri": _uri(name, path),
            "text": text[offset:end],
            "offset": offset,
            "total_chars": len(text),
            "next_offset": end if end < len(text) else None,
        }

    mcp.resource(INDEX_URI, name="knowledge_catalog_skill_index", mime_type="application/json")(lambda: index)
    for entry, paths in catalog:
        name = entry["name"]
        mcp.add_resource(
            FunctionResource(
                uri=entry["files_uri"],
                name=f"{name}/index",
                mime_type="application/json",
                fn=partial(json.dumps, document_indexes[name]),
            )
        )
        for path in paths:
            mcp.add_resource(
                FunctionResource(
                    uri=_uri(name, path),
                    name=f"{name}/{path}",
                    mime_type=_mime(path),
                    fn=partial(_read_document, name, path),
                )
            )
