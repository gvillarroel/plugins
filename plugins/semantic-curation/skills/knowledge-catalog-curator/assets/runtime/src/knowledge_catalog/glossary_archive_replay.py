"""Verify a Knowledge Catalog glossary ZIP with the Python standard library."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from zipfile import BadZipFile, ZipFile

FORMAT = "knowledge-catalog/domain-glossary-v1"


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_glossary_archive(archive, domain_id=None, revision=None):
    with ZipFile(archive) as bundle:
        names = bundle.namelist()
        _require(len(set(names)) == len(names), "Duplicate archive member.")
        data = json.loads(bundle.read("glossary/supporting-passages.json"))
        owner, number = data["domain_id"], data["domain_revision"]
        _require(data["format"] == FORMAT and isinstance(owner, str) and owner and type(number) is int
                 and number >= 1, "Invalid glossary identity.")
        _require(domain_id is None or owner == domain_id, "Different glossary domain.")
        _require(revision is None or number == revision, "Different glossary revision.")
        documents = {}
        totals = Counter()
        for key, term in data["terms"].items():
            _require(term["id"] == key and term["domain_id"] == owner, "Definition belongs to a different term or domain.")
            digest = _digest(term["definition"])
            _require(term["definition_sha256"] == digest, "Definition digest mismatch.")
            primary = term["definition_citation"]
            _require((primary is not None) == (term["definition_status"] == "verbatim"), "Invalid primary citation status.")
            for cite in term["supporting_passages"]:
                _require(cite["domain_id"] == owner and cite["term_id"] == key and cite["definition_sha256"] == digest
                         and cite["version_status"] == "current" and cite["claim_id"] and cite["question"].strip()
                         and type(cite["reviewed_revision"]) is int and 1 <= cite["reviewed_revision"] <= number,
                         "Supporting citation belongs to a different definition, domain or review.")
            if primary is not None:
                _require(primary["source_is_current"] is True, "Primary citation uses a superseded document.")
            for cite in ([primary] if primary is not None else []) + term["supporting_passages"]:
                sid, sha = cite["source_id"], cite["sha256"]
                member = f"glossary/sources/{sid}/{sha}.json"
                _require(cite["document_member"] == member, "Citation identifies a different archive member.")
                if member not in documents:
                    doc = json.loads(bundle.read(member))
                    _require((doc["domain_id"], doc["source_id"], doc["sha256"]) == (owner, sid, sha),
                             "Document belongs to a different domain, source or version.")
                    passages = doc["passages"]
                    _require(_digest("\n\n".join(p["text"] for p in passages)) == sha, "Document digest mismatch.")
                    indexed = {}
                    offset = 0
                    for p in passages:
                        indexed.setdefault(p["locator"], []).append((offset, p["text"]))
                        offset += len(p["text"]) + 2
                    documents[member] = indexed
                candidates = documents[member].get(cite["locator"], [])
                _require(len(candidates) == 1, "Unresolved or ambiguous passage locator.")
                offset, text = candidates[0]
                _require(cite["quote"] and cite["quote"] in text, "Unresolved passage or quotation.")
                if "passage" in cite:
                    _require(cite["passage"] == text, "Supporting passage differs from its source.")
                if "read_domain_document" in cite:
                    request = cite["read_domain_document"]
                    _require((request["domain_id"], request["source_id"], request["sha256"]) == (owner, sid, sha)
                             and request["offset"] == offset + text.index(cite["quote"])
                             and request["limit"] == len(cite["quote"]), "Document read coordinates differ from the citation.")
            totals["primary_citations"] += primary is not None
            totals["supporting_citations"] += len(term["supporting_passages"])
            totals["pending_reviews"] += len(term["review_issues"])
        _require(set(documents) == {n for n in names if n.startswith("glossary/sources/")}, "Unreferenced source in archive.")
    return {
        "domain_id": owner, "domain_revision": number, "terms": len(data["terms"]),
        "documents": len(documents), "primary_citations": totals["primary_citations"],
        "supporting_citations": totals["supporting_citations"], "pending_reviews": totals["pending_reviews"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain")
    parser.add_argument("--revision", type=int)
    args = parser.parse_args()
    try:
        print(json.dumps(verify_glossary_archive(sys.argv[0], args.domain, args.revision), ensure_ascii=False))
    except (BadZipFile, ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Glossary verification failed: {exc}\n")
