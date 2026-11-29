"""Reviewed clause-to-passage links in one domain, independent of the definition's primary citation."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import domains
from .domain_semantics import _advance, _json, _sha, pin_document_quote

SCHEMA = """
CREATE TABLE IF NOT EXISTS glossary_support (
  domain_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'glossary' CHECK(kind='glossary'), term_id TEXT NOT NULL,
  claim_id TEXT NOT NULL, reviewed_revision INTEGER NOT NULL, reviewed_definition TEXT NOT NULL,
  question TEXT NOT NULL, witnesses TEXT NOT NULL,
  PRIMARY KEY(domain_id,term_id,claim_id),
  FOREIGN KEY(domain_id,kind,term_id) REFERENCES items(domain_id,kind,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS glossary_support_proposals (
  domain_id TEXT NOT NULL REFERENCES domains(id), id TEXT NOT NULL, revision INTEGER NOT NULL,
  changes TEXT NOT NULL, applied_revision INTEGER, PRIMARY KEY(domain_id,id)
);
"""
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Witness(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    domain_id: Identifier
    source_id: Identifier
    sha256: Digest
    locator: str = Field(min_length=1, max_length=512)
    quote: str = Field(min_length=1, max_length=4000)


class GlossaryClaimChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["upsert", "remove"] = "upsert"
    term_id: Identifier
    definition_sha256: Digest
    claim_id: Identifier
    question: str = Field(default="", max_length=512)
    witnesses: list[Witness] = Field(default_factory=list, max_length=10)


def glossary_support_rows(conn, domain_id):
    return [
        {
            **dict(r),
            "definition_sha256": _sha(r["reviewed_definition"]),
            "witnesses": json.loads(r["witnesses"]),
        }
        for r in conn.execute(
            """SELECT domain_id,term_id,claim_id,reviewed_revision,reviewed_definition,
                question,witnesses FROM glossary_support WHERE domain_id=? ORDER BY term_id,claim_id""",
            (domain_id,),
        )
    ]


def glossary_support(conn, domain_id, *, include_historical=False, term_ids=None, require_unique=False):
    output = {}
    cache = {}
    for row in conn.execute(
        """SELECT s.*,i.description AS definition FROM glossary_support s JOIN items i
              ON i.domain_id=s.domain_id AND i.kind=s.kind AND i.id=s.term_id
              WHERE s.domain_id=? ORDER BY s.term_id,s.claim_id""",
        (domain_id,),
    ):
        term = row["term_id"]
        if term_ids is not None and term not in term_ids:
            continue
        item = output.setdefault(term, {"supporting_passages": [], "review_issues": []})

        def issue(reason, w=None):
            item["review_issues"].append(
                {
                    "term_id": term,
                    "claim_id": row["claim_id"],
                    "reason": reason,
                    **({k: w[k] for k in ("source_id", "sha256", "locator")} if w else {}),
                }
            )

        if row["definition"] != row["reviewed_definition"]:
            issue("definition_changed")
            continue
        for w in json.loads(row["witnesses"]):
            status, cite = pin_document_quote(conn, domain_id, w, cache, require_unique=require_unique)
            if cite and (include_historical or status == "current"):
                item["supporting_passages"].append(
                    {
                        **cite,
                        "term_id": term,
                        "claim_id": row["claim_id"],
                        "question": row["question"],
                        "definition_sha256": _sha(row["definition"]),
                        "reviewed_revision": row["reviewed_revision"],
                    }
                )
            else:
                issue(status, w)
    return output


def _prepare(conn, domain_id, changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
        raise ValueError("Choose between 1 and 100 glossary claims in a proposal.")
    result = []
    seen = set()
    cache = {}
    for raw in changes:
        c = GlossaryClaimChange.model_validate(raw).model_dump()
        key = (c["term_id"], c["claim_id"])
        if key in seen:
            raise ValueError("Each term and claim may appear once in a proposal.")
        seen.add(key)
        term = conn.execute(
            "SELECT description FROM items WHERE domain_id=? AND kind='glossary' AND id=?",
            (domain_id, key[0]),
        ).fetchone()
        if not term or _sha(term[0]) != c["definition_sha256"]:
            raise ValueError("The glossary definition is missing or its digest changed.")
        c["question"] = c["question"].strip()
        if c["operation"] == "remove":
            if c["witnesses"] or c["question"]:
                raise ValueError("A claim removal takes only the term, claim ID and definition digest.")
        else:
            if not c["question"] or not c["witnesses"]:
                raise ValueError("Each reviewed claim requires a question and at least one witness.")
            c["witnesses"].sort(key=_json)
            if len({_json(w) for w in c["witnesses"]}) != len(c["witnesses"]):
                raise ValueError("Duplicate glossary witness.")
            for w in c["witnesses"]:
                status, proof = pin_document_quote(conn, domain_id, w, cache)
                if not proof or status != "current":
                    raise ValueError("Invalid glossary witness: " + status)
        result.append(c)
    return sorted(result, key=lambda r: (r["term_id"], r["claim_id"]))


def _same(prior, c):
    return (
        not prior
        if c["operation"] == "remove"
        else bool(prior) and all(prior[k] == c[k] for k in ("definition_sha256", "question", "witnesses"))
    )


def preview_glossary_support(store, domain_id, expected_revision, changes):
    with store._transaction(write=True) as conn:
        domains._revision(store._summary(conn, domain_id), expected_revision)
        clean = _prepare(conn, domain_id, changes)
        old = {(r["term_id"], r["claim_id"]): r for r in glossary_support_rows(conn, domain_id)}
        altered = sum(not _same(old.get((r["term_id"], r["claim_id"])), r) for r in clean)
        ident = _sha(_json([domain_id, expected_revision, clean]))
        conn.execute(
            "DELETE FROM glossary_support_proposals WHERE domain_id=? AND revision<? AND applied_revision IS NULL",
            (domain_id, expected_revision),
        )
        conn.execute(
            "INSERT OR IGNORE INTO glossary_support_proposals VALUES (?,?,?,?,NULL)",
            (domain_id, ident, expected_revision, _json(clean)),
        )
    return {
        "domain_id": domain_id,
        "expected_revision": expected_revision,
        "proposal_id": ident,
        "changed_claims": altered,
        "changes": clean,
    }


def _store_claim(conn, record):
    conn.execute(
        """INSERT INTO glossary_support(domain_id,term_id,claim_id,reviewed_revision,reviewed_definition,question,witnesses)
            VALUES (:domain_id,:term_id,:claim_id,:reviewed_revision,:reviewed_definition,:question,:witnesses)
            ON CONFLICT(domain_id,term_id,claim_id) DO UPDATE SET reviewed_revision=excluded.reviewed_revision,
            reviewed_definition=excluded.reviewed_definition,question=excluded.question,witnesses=excluded.witnesses""",
        {**record, "witnesses": _json(record["witnesses"])},
    )


def apply_glossary_support(store, domain_id, expected_revision, proposal_id):
    with store._transaction(write=True) as conn:
        domain = store._summary(conn, domain_id)
        p = conn.execute(
            "SELECT * FROM glossary_support_proposals WHERE domain_id=? AND id=?", (domain_id, proposal_id)
        ).fetchone()
        if not p or type(expected_revision) is not int or p["revision"] != expected_revision:
            raise ValueError("Prepare a glossary proposal for this domain and revision.")
        if p["applied_revision"] is not None:
            return {
                "domain_id": domain_id,
                "applied_revision": p["applied_revision"],
                "already_applied": True,
            }
        domains._revision(domain, expected_revision)
        clean = _prepare(conn, domain_id, json.loads(p["changes"]))
        if _sha(_json([domain_id, expected_revision, clean])) != proposal_id:
            raise ValueError("The glossary proposal is no longer identical.")
        old = {(r["term_id"], r["claim_id"]): r for r in glossary_support_rows(conn, domain_id)}
        changed = [r for r in clean if not _same(old.get((r["term_id"], r["claim_id"])), r)]
        revision = expected_revision
        if changed:
            revision = _advance(
                conn, domain_id, revision, "glossary-support", f"{len(changed)} claims · {proposal_id[:12]}"
            )
            for c in changed:
                if c["operation"] == "remove":
                    conn.execute(
                        "DELETE FROM glossary_support WHERE domain_id=? AND term_id=? AND claim_id=?",
                        (domain_id, c["term_id"], c["claim_id"]),
                    )
                else:
                    definition = conn.execute(
                        "SELECT description FROM items WHERE domain_id=? AND kind='glossary' AND id=?",
                        (domain_id, c["term_id"]),
                    ).fetchone()[0]
                    _store_claim(
                        conn,
                        {
                            **c,
                            "domain_id": domain_id,
                            "reviewed_revision": revision,
                            "reviewed_definition": definition,
                        },
                    )
        conn.execute(
            "UPDATE glossary_support_proposals SET applied_revision=? WHERE domain_id=? AND id=?",
            (revision, domain_id, proposal_id),
        )
    return {
        "domain_id": domain_id,
        "applied_revision": revision,
        "already_applied": False,
        "changed_claims": len(changed),
    }


def restore_glossary_support(conn, domain_id, revision, records):
    """Check every pin, allowing a retained historical witness or a definition superseded after its review."""
    seen = set()
    cache = {}
    for r in records:
        key = (r["term_id"], r["claim_id"])
        if (
            key in seen
            or r["domain_id"] != domain_id
            or type(r["reviewed_revision"]) is not int
            or not 1 <= r["reviewed_revision"] <= revision
        ):
            raise ValueError("Invalid glossary attribution scope, review revision or duplicate claim.")
        seen.add(key)
        if _sha(r["reviewed_definition"]) != r["definition_sha256"]:
            raise ValueError("The reviewed definition digest differs.")
        fields = {k: r[k] for k in ("term_id", "claim_id", "definition_sha256", "question", "witnesses")}
        clean = GlossaryClaimChange.model_validate(fields).model_dump()
        if (
            not clean["question"].strip()
            or not clean["witnesses"]
            or len({_json(w) for w in clean["witnesses"]}) != len(clean["witnesses"])
        ):
            raise ValueError("An imported glossary claim lacks a question or distinct witnesses.")
        if not conn.execute(
            "SELECT 1 FROM items WHERE domain_id=? AND kind='glossary' AND id=?", (domain_id, key[0])
        ).fetchone():
            raise ValueError("A glossary term is missing from this snapshot.")
        for w in clean["witnesses"]:
            reason, proof = pin_document_quote(conn, domain_id, w, cache)
            if not proof:
                raise ValueError("Invalid glossary witness: " + reason)
        _store_claim(conn, r)
