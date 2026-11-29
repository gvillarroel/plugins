"""Freeze current editorial definitions and their reviewed citations inside one domain read."""

import hashlib
import json
from importlib.resources import files
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from .domain_glossary_lookup import _document, _record_evidence
from .domain_glossary_support import glossary_support
from .domains import _revision


def glossary_entries(conn, domain_id):
    """Use the same domain-scoped judgments as lookup, omitting superseded passages from current exports."""
    support = glossary_support(conn, domain_id)
    cache = {}
    entries = {}
    records = conn.execute(
        """SELECT i.id,i.title,i.description,e.source_id,e.sha256,e.locator,e.quote
           FROM items i LEFT JOIN semantic_evidence e USING(domain_id,kind,id)
           WHERE i.domain_id=? AND i.kind='glossary' ORDER BY i.title COLLATE NOCASE,i.id""",
        (domain_id,),
    )
    for row in records:
        source_id = row["source_id"]
        doc = _document(conn, domain_id, (source_id, row["sha256"]), cache) if source_id else None
        status, citation = _record_evidence(row, doc)
        if status == "verbatim" and not citation["source_is_current"]:
            status = "historical_verified"
        entry = {
            "id": row["id"],
            "domain_id": domain_id,
            "title": row["title"],
            "definition": row["description"],
            "definition_sha256": hashlib.sha256(row["description"].encode("utf-8")).hexdigest(),
            "definition_status": status,
            "definition_citation": citation if status == "verbatim" else None,
            **support.get(row["id"], {"supporting_passages": [], "review_issues": []}),
        }
        entries[row["id"]] = entry
    return entries


def build_glossary_archive(store, domain_id, expected_revision=None):
    from .glossary_archive_replay import FORMAT

    def encoded(value):
        return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()

    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        if expected_revision is not None:
            _revision(domain, expected_revision)
        revision = domain["revision"]
        entries = glossary_entries(conn, domain_id)
        members = {}
        for entry in entries.values():
            citations = list(entry["supporting_passages"])
            if entry["definition_citation"]:
                citations.append(entry["definition_citation"])
            for cite in citations:
                source_id, sha256 = cite["source_id"], cite["sha256"]
                path = f"glossary/sources/{source_id}/{sha256}.json"
                cite["document_member"] = path
                if path in members:
                    continue
                row = conn.execute(
                    """SELECT title,url,passages FROM domain_documents
                       WHERE domain_id=? AND source_id=? AND sha256=? AND current=1""",
                    (domain_id, source_id, sha256),
                ).fetchone()
                if row is None:
                    raise ValueError("A glossary citation does not have a current captured document in this domain.")
                members[path] = encoded({
                    "domain_id": domain_id, "source_id": source_id, "sha256": sha256,
                    "title": row["title"], "url": row["url"], "passages": json.loads(row["passages"]),
                })
    members["glossary/supporting-passages.json"] = encoded({
        "format": FORMAT, "domain_id": domain_id, "domain_revision": revision, "terms": entries,
    })
    members["README.md"] = (
        f"# {domain['title']} glossary\n\nDomain `{domain_id}`, revision {revision}.\n\n"
        "Open glossary/supporting-passages.json to read the definitions and their primary and supporting citations. "
        "Each supporting question identifies the part of the definition it addresses. Review issues identify "
        "claims awaiting a fresh review. Uncited definitions remain listed. Source files contain the complete "
        "captured paragraphs of the versions used by the current citations.\n\n"
        "Run `python <archive.zip>` to verify the definitions, domain ownership, document digests, locators and "
        "quoted text offline. Use `--domain ID --revision N` to check the expected identity. A successful check "
        "confirms internal consistency. Curators review the meaning of each passage.\n"
    ).encode()
    members["__main__.py"] = files("knowledge_catalog").joinpath("glossary_archive_replay.py").read_bytes()
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for path, data in sorted(members.items()):
            archive.writestr(ZipInfo(path), data, compress_type=ZIP_DEFLATED)
    return revision, stream.getvalue()
