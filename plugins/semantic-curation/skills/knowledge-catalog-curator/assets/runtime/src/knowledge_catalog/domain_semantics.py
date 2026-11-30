"""Versioned web documents and citation-checked editorial changes in one domain."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import domains

SCHEMA = """
CREATE TABLE IF NOT EXISTS domain_documents (
  domain_id TEXT NOT NULL, source_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind='source'),
  sha256 TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, language TEXT NOT NULL,
  fetched_at TEXT NOT NULL, passages TEXT NOT NULL, passage_count INTEGER NOT NULL,
  text_length INTEGER NOT NULL, current INTEGER NOT NULL CHECK(current IN (0,1)),
  PRIMARY KEY(domain_id,source_id,sha256),
  FOREIGN KEY(domain_id,kind,source_id) REFERENCES items(domain_id,kind,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS latest_document ON domain_documents(domain_id,source_id) WHERE current=1;
CREATE TABLE IF NOT EXISTS domain_web_prefixes (
  domain_id TEXT NOT NULL REFERENCES domains(id), prefix TEXT NOT NULL, PRIMARY KEY(domain_id,prefix)
);
CREATE TABLE IF NOT EXISTS semantic_evidence (
  domain_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, source_id TEXT NOT NULL, sha256 TEXT NOT NULL,
  locator TEXT NOT NULL, quote TEXT NOT NULL, relation TEXT, target_id TEXT,
  PRIMARY KEY(domain_id,kind,id),
  FOREIGN KEY(domain_id,kind,id) REFERENCES items(domain_id,kind,id),
  FOREIGN KEY(domain_id,source_id,sha256) REFERENCES domain_documents(domain_id,source_id,sha256),
  FOREIGN KEY(domain_id,kind,target_id) REFERENCES items(domain_id,kind,id) DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE IF NOT EXISTS semantic_proposals (
  domain_id TEXT NOT NULL REFERENCES domains(id), id TEXT NOT NULL, revision INTEGER NOT NULL,
  changes TEXT NOT NULL, applied_revision INTEGER,
  PRIMARY KEY(domain_id,id)
);
CREATE TABLE IF NOT EXISTS feature_assessments (
  domain_id TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind='taxonomy'), id TEXT NOT NULL,
  subject_id TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('documented','conditional','unsupported')),
  PRIMARY KEY(domain_id,kind,id),
  FOREIGN KEY(domain_id,kind,id) REFERENCES semantic_evidence(domain_id,kind,id) ON DELETE CASCADE,
  FOREIGN KEY(domain_id,kind,subject_id) REFERENCES items(domain_id,kind,id) DEFERRABLE INITIALLY DEFERRED
);
"""


class FeatureAssessment(BaseModel):
    """A cited finding about a subject. Its broader category is the feature being assessed."""

    model_config = ConfigDict(extra="forbid", strict=True)
    subject_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    state: Literal["documented", "conditional", "unsupported"]


class SemanticChange(BaseModel):
    """Definition and exact supporting quote. Each ID belongs only to the domain of the proposal."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    kind: Literal["glossary", "ontology", "taxonomy", "context"]
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    title: str = Field(min_length=1, max_length=512)
    description: str = Field(min_length=1, max_length=4096)
    source_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,62}$")
    locator: str = Field(min_length=1, max_length=512)
    quote: str = Field(min_length=1, max_length=400)
    subtype: str | None = Field(default=None, max_length=256)
    relation: Literal["is_a", "broader"] | None = None
    target_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{0,62}$")
    assessment: FeatureAssessment | None = None


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _advance(conn, domain_id, expected, action, note):
    revision = expected + 1
    conn.execute("UPDATE domains SET revision=?,status='draft' WHERE id=?", (revision, domain_id))
    domains._log(conn, domain_id, revision, action, note)
    return revision


def _document(conn, domain_id, source_id, sha256):
    terms = "sha256=?" if sha256 else "current=1"
    params = (domain_id, domains._id(source_id), sha256) if sha256 else (domain_id, domains._id(source_id))
    row = conn.execute(
        f"SELECT * FROM domain_documents WHERE domain_id=? AND source_id=? AND {terms}", params
    ).fetchone()
    if row is None:
        raise ValueError("The specified domain does not contain that document version.")
    return row


def indexed_document(conn, domain_id, source_id, sha256, cache):
    """Cache one verified source version and its locator-to-code-point offsets."""
    key = (domain_id, source_id, sha256)
    if key not in cache:
        doc = conn.execute(
            """SELECT title,url,current,passages FROM domain_documents
            WHERE domain_id=? AND source_id=? AND sha256=?""",
            key,
        ).fetchone()
        record = None
        if doc:
            passages = json.loads(doc["passages"])
            offsets = {}
            cursor = 0
            for p in passages:
                offsets.setdefault(p["locator"], []).append((cursor, p["text"]))
                cursor += len(p["text"]) + 2
            record = (doc, offsets, _sha("\n\n".join(p["text"] for p in passages)) == key[2])
        cache[key] = record
    return cache[key]


def pin_document_quote(conn, domain_id, witness, cache, *, require_unique=False):
    """Resolve Unicode code-point offsets in one exact captured document version."""
    if witness["domain_id"] != domain_id:
        return "foreign_domain", None
    saved = indexed_document(conn,domain_id,witness["source_id"],witness["sha256"],cache)
    if saved is None:
        return "pinned_version_missing", None
    doc, offsets, verified = saved
    if not verified:
        return "document_digest_mismatch", None
    candidates = offsets.get(witness["locator"], [])
    if len(candidates) != 1:
        return "locator_missing_or_ambiguous", None
    start, passage = candidates[0]
    quote = witness["quote"]
    if not quote.strip() or quote not in passage:
        return "quotation_mismatch", None
    location = passage.index(quote)
    if require_unique and passage.find(quote, location + 1) != -1:
        return "ambiguous_quotation", None
    status = "current" if doc["current"] else "historical_verified"
    return status, {
        **witness,
        "source_title": doc["title"],
        "url": doc["url"],
        "passage": passage,
        "version_status": status,
        "read_domain_document": {
            "domain_id": domain_id,
            "source_id": witness["source_id"],
            "sha256": witness["sha256"],
            "offset": start + location,
            "limit": len(quote),
        },
    }


def _header(row):
    return {
        k: row[k]
        for k in (
            "source_id",
            "title",
            "url",
            "sha256",
            "language",
            "fetched_at",
            "passage_count",
            "text_length",
        )
    }


def _capture(store, conn, domain_id, page, *, replace_current=None):
    url = domains._string(page["url"], "url", 8192, True)
    canonical = conn.execute(
        "SELECT source_id FROM domain_documents WHERE domain_id=? AND url=? AND current=1",
        (domain_id, url),
    ).fetchone()
    # An editorially replaced source keeps its original catalog ID and assignments.
    source_id = domains._id(canonical[0] if canonical else page["id"])
    if replace_current:
        previous_id, previous_hash = replace_current
        source_id = domains._id(previous_id)
        if canonical and canonical[0] != source_id:
            raise ValueError("The replacement URL already belongs to another source in this domain.")
    passages = page["passages"]
    text = "\n\n".join(p["text"] for p in passages)
    digest = _sha(text)
    if (
        not passages
        or len({p["locator"] for p in passages}) != len(passages)
        or text != page["text"]
        or digest != page["sha256"]
    ):
        raise ValueError("The passages do not match the captured document or its digest.")
    existing = conn.execute(
        "SELECT * FROM domain_documents WHERE domain_id=? AND source_id=? AND current=1",
        (domain_id, source_id),
    ).fetchone()
    if replace_current and (not existing or existing["sha256"] != previous_hash):
        raise ValueError("The source changed before the replacement could be applied.")
    if replace_current and existing["url"] != url and conn.execute(
        "SELECT 1 FROM domain_documents WHERE domain_id=? AND source_id=? AND sha256=? AND url<>?",
        (domain_id, source_id, digest, url),
    ).fetchone():
        raise ValueError("An identical document version already has a different source URL.")
    if existing and existing["url"] != url and not replace_current:
        raise ValueError("The document ID belongs to another URL in this domain.")
    if existing and existing["sha256"] == digest:
        return _header(existing), False
    fields = dict(
        kind="source",
        id=source_id,
        title=page["title"],
        subtype="Web document",
        reference=url,
        description=next((p["text"] for p in passages if len(p["text"]) > 40), passages[0]["text"])[:360],
    )
    store._save_item(conn, domain_id, fields, edit=bool(existing), origin="web")
    conn.execute(
        "UPDATE domain_documents SET current=0 WHERE domain_id=? AND source_id=? AND current=1",
        (domain_id, source_id),
    )
    conn.execute(
        """INSERT INTO domain_documents VALUES (?,?,'source',?,?,?,?,?,?,?,?,1)
                    ON CONFLICT(domain_id,source_id,sha256) DO UPDATE SET current=1""",
        (
            domain_id,
            source_id,
            digest,
            page["title"],
            url,
            page.get("language", ""),
            page["fetched_at"],
            _json(passages),
            len(passages),
            len(text),
        ),
    )
    return _header(_document(conn, domain_id, source_id, digest)), True


class DomainSemantics:
    def __init__(self, store):
        self.store = store

    @staticmethod
    def with_evidence(conn, domain_id, items):
        by_key = {(item["kind"], item["id"]): item for item in items}
        for row in conn.execute(
            """SELECT source_id,title,url,sha256,language,fetched_at,passage_count,text_length
                                   FROM domain_documents WHERE domain_id=? AND current=1""",
            (domain_id,),
        ):
            by_key["source", row["source_id"]]["document"] = _header(row)
        for row in conn.execute(
            """SELECT e.kind,e.id,e.source_id,e.locator,e.quote,e.sha256,d.url,e.relation,e.target_id
                                   FROM semantic_evidence e JOIN domain_documents d USING(domain_id,source_id,sha256)
                                   WHERE e.domain_id=?""",
            (domain_id,),
        ):
            by_key[row["kind"], row["id"]]["evidence"] = {
                k: row[k] for k in row.keys() if k not in {"kind", "id"}
            }
        for row in conn.execute("SELECT * FROM feature_assessments WHERE domain_id=?", (domain_id,)):
            by_key[row["kind"], row["id"]]["assessment"] = {
                "subject_id": row["subject_id"], "state": row["state"]
            }
        return items

    @staticmethod
    def _web_prefixes(conn, domain_id):
        return [r[0] for r in conn.execute(
            "SELECT prefix FROM domain_web_prefixes WHERE domain_id=? ORDER BY prefix", (domain_id,)
        )]

    def allow_web_prefixes(self, domain_id, prefixes):
        from .web_corpus import _url

        normalized = [_url(prefix) for prefix in prefixes]
        with self.store._transaction(write=True) as conn:
            self.store._summary(conn, domain_id)
            conn.executemany("INSERT OR IGNORE INTO domain_web_prefixes VALUES (?,?)",
                             [(domain_id, p) for p in normalized])
            return {"domain_id": domain_id, "allowed_prefixes": self._web_prefixes(conn, domain_id)}

    def discover_domain_documents(
        self, domain_id, expected_revision, seeds, topics, max_pages=24, max_depth=2, max_results=10, save=False
    ):
        from .web_discovery import discover_pages

        if type(save) is not bool:
            raise ValueError("save must be a boolean.")
        with self.store._transaction() as conn:
            domains._revision(self.store._summary(conn, domain_id), expected_revision)
            prefixes = self._web_prefixes(conn, domain_id)
        report, pages = discover_pages(seeds, topics, max_pages, max_depth, max_results, extra_prefixes=prefixes)
        captured = self._save_web_pages(domain_id, expected_revision, pages if save else [])
        for match, document in zip(report["matches"], captured["documents"]):
            match["source_id"] = document["source_id"]
        return {**captured, **report, "save_requested": save}

    def capture_discovered_documents(self, domain_id, expected_revision, candidates):
        from .web_discovery import capture_selected

        with self.store._transaction() as conn:
            domains._revision(self.store._summary(conn, domain_id), expected_revision)
            prefixes = self._web_prefixes(conn, domain_id)
        pages = capture_selected(candidates, extra_prefixes=prefixes)
        return self._save_web_pages(domain_id, expected_revision, pages)

    def crawl_domain_documents(self, domain_id, expected_revision, seed_url, max_pages=3, follow_prefix=None):
        from .web_corpus import crawl_pages

        with self.store._transaction() as conn:
            domains._revision(self.store._summary(conn, domain_id), expected_revision)
            prefixes = self._web_prefixes(conn, domain_id)
        options = {"extra_prefixes": prefixes} if prefixes else {}
        pages = crawl_pages(seed_url, max_pages, follow_prefix=follow_prefix, **options)
        if not pages:
            raise ValueError("The crawl returned no documents.")
        return self._save_web_pages(domain_id, expected_revision, pages)

    def _save_web_pages(self, domain_id, expected_revision, pages):
        with self.store._transaction(write=bool(pages)) as conn:
            domains._revision(self.store._summary(conn, domain_id), expected_revision)
            result = [_capture(self.store, conn, domain_id, page) for page in pages]
            updated = [header["source_id"] for header, changed in result if changed]
            if updated:
                _advance(conn, domain_id, expected_revision, "crawl", ", ".join(updated))
            return {
                "domain": self.store._visible_domain(conn, domain_id),
                "documents": [h for h, _ in result],
                "changed": updated,
            }

    def read_domain_document(self, domain_id, source_id, offset=0, limit=4000, sha256=None, expected_revision=None):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 16000:
            raise ValueError("Use a nonnegative offset and a limit between 1 and 16,000 characters.")
        with self.store._transaction() as conn:
            domain = self.store._summary(conn, domain_id)
            if expected_revision is not None:
                domains._revision(domain, expected_revision)
            doc = _document(conn, domain_id, source_id, sha256)
            page = []
            cursor = 0
            paragraphs = json.loads(doc["passages"])
            if expected_revision is not None and sha256 and _sha("\n\n".join(p["text"] for p in paragraphs)) != sha256:
                raise ValueError("The saved document text differs from the pinned source version.")
            for paragraph in paragraphs:
                body = paragraph["text"]
                start = max(cursor, offset)
                end = min(cursor + len(body), offset + limit)
                if start < end:
                    page.append(
                        {
                            "locator": paragraph["locator"],
                            "offset": start,
                            "text": body[start - cursor : end - cursor],
                        }
                    )
                cursor += len(body) + 2
            return {
                "domain_id": domain_id,
                "document": _header(doc),
                **({"domain_revision": domain["revision"]} if expected_revision is not None else {}),
                "passages": page,
                "next_offset": offset + limit if offset + limit < doc["text_length"] else None,
            }

    def compare_domains(self, domain_id, other_domain_id):
        if domain_id == other_domain_id:
            raise ValueError("Select two different domains.")
        with self.store._transaction() as conn:
            left, right = (self.store._visible_domain(conn, i) for i in (domain_id, other_domain_id))
            return {
                "domains": [left, right],
                "difference": {k: right["counts"][k] - left["counts"][k] for k in domains.KINDS},
            }

    def _plan(self, conn, domain_id, changes):
        if not isinstance(changes, list) or not 1 <= len(changes) <= 100:
            raise ValueError("Submit between 1 and 100 records per proposal.")
        snapshot = self.store._snapshot(conn, domain_id)
        items = {(i["kind"], i["id"]): i for i in snapshot["items"]}
        planned = {}
        docs = {}
        diff = []
        counts = Counter(snapshot["domain"]["counts"])
        for raw in changes:
            row = SemanticChange.model_validate(raw).model_dump(exclude_unset=True)
            for field in ("title", "subtype", "description", "locator", "quote"):
                if row.get(field) and "\0" in row[field]:
                    raise ValueError(f"Invalid value for {field}.")
            key = row["kind"], row["id"]
            if key in planned or row["id"].startswith("gcp-"):
                raise ValueError(
                    "Each proposed record needs a unique editorial ID within its category."
                )
            old = items.get(key)
            if old and old["origin"] != "semantic":
                raise ValueError("That ID belongs to another record in the domain. Choose a different ID.")
            source = row["source_id"]
            if source not in docs:
                doc = _document(conn, domain_id, source, None)
                docs[source] = (doc, {p["locator"]: p["text"] for p in json.loads(doc["passages"])})
            doc, passages = docs[source]
            if row["quote"] not in passages.get(row["locator"], ""):
                raise ValueError(
                    f"The quotation for {row['id']} must appear verbatim in the source passage."
                )
            previous = old["evidence"] if old else {}
            if ("relation" in row) != ("target_id" in row):
                raise ValueError("Supply relation and target_id together.")
            relation = row.get("relation", previous.get("relation"))
            target = row.get("target_id", previous.get("target_id"))
            if bool(relation) != bool(target) or (
                relation and {"taxonomy": "broader", "ontology": "is_a"}.get(key[0]) != relation
            ):
                raise ValueError(
                    "Use broader for a taxonomy or is_a for an ontology, and supply the target."
                )
            evidence = dict(
                source_id=source,
                locator=row["locator"],
                quote=row["quote"],
                sha256=doc["sha256"],
                url=doc["url"],
                relation=relation,
                target_id=target,
            )
            default_subtype = {"glossary": "Term", "taxonomy": "Category", "ontology": "Class", "context": "Domain context"}[key[0]]
            after = {
                "title": row["title"],
                "description": row["description"],
                "subtype": row.get("subtype") or (old["subtype"] if old else default_subtype),
                "evidence": evidence,
            }
            assessment = row.get("assessment", old.get("assessment") if old else None)
            if assessment is not None or (old and old.get("assessment")):
                after["assessment"] = assessment
            before = {k: old.get(k) for k in after} if old else None
            op = "add" if old is None else "unchanged" if before == after else "edit"
            planned[key] = after
            diff.append(dict(kind=key[0], id=key[1], operation=op, before=before, after=after))
            if op == "add":
                counts[key[0]] += 1
        _check_hierarchy(items, planned)
        _check_assessments({**items, **planned})
        return diff, dict(counts)

    def preview_semantic_changes(self, domain_id, expected_revision, changes):
        with self.store._transaction(write=True) as conn:
            domain = self.store._summary(conn, domain_id)
            domains._revision(domain, expected_revision)
            diff, counts = self._plan(conn, domain_id, changes)
            proposal = _sha(_json([domain_id, expected_revision, diff]))
            conn.execute(
                "DELETE FROM semantic_proposals WHERE domain_id=? AND revision<? AND applied_revision IS NULL",
                (domain_id, expected_revision),
            )
            conn.execute(
                "INSERT OR IGNORE INTO semantic_proposals VALUES (?,?,?,?,NULL)",
                (domain_id, proposal, expected_revision, _json(diff)),
            )
            return {
                "domain_id": domain_id,
                "expected_revision": expected_revision,
                "proposal_id": proposal,
                "counts_before": domain["counts"],
                "counts_after": counts,
                "changes": diff,
            }

    def reviewed_proposal(self, conn, domain_id, expected_revision, proposal_id):
        proposal = conn.execute(
            "SELECT * FROM semantic_proposals WHERE domain_id=? AND id=?", (domain_id, proposal_id)
        ).fetchone()
        if not proposal or type(expected_revision) is not int or proposal["revision"] != expected_revision:
            raise ValueError("Prepare a proposal for this domain and its current revision.")
        if _sha(_json([domain_id, expected_revision, json.loads(proposal["changes"])])) != proposal_id:
            raise ValueError("The saved semantic changes differ from their preview. Preview the changes again.")
        return proposal

    def apply_semantic_changes(self, domain_id, expected_revision, proposal_id):
        with self.store._transaction(write=True) as conn:
            domain = self.store._summary(conn, domain_id)
            proposal = self.reviewed_proposal(conn, domain_id, expected_revision, proposal_id)
            if proposal["applied_revision"] is not None:
                return {
                    "domain": self.store._visible_domain(conn, domain_id),
                    "applied_revision": proposal["applied_revision"],
                    "already_applied": True,
                }
            domains._revision(domain, expected_revision)
            return self._write_reviewed_changes(conn, domain_id, expected_revision, proposal)

    def _write_reviewed_changes(self, conn, domain_id, current_revision, proposal):
        """Write a checked proposal using the caller's locked domain and transaction."""
        proposal_id = proposal["id"]
        diff = [entry for entry in json.loads(proposal["changes"]) if entry["operation"] != "unchanged"]
        for entry in diff:
            after = entry["after"]
            fields = {k: after[k] for k in ("title", "description", "subtype")}
            evidence = after["evidence"]
            fields.update(kind=entry["kind"], id=entry["id"], reference=evidence["url"])
            self.store._save_item(
                conn, domain_id, fields, edit=entry["operation"] == "edit", origin="semantic"
            )
            conn.execute(
                """INSERT INTO semantic_evidence VALUES (?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(domain_id,kind,id) DO UPDATE SET source_id=excluded.source_id,sha256=excluded.sha256,
                            locator=excluded.locator,quote=excluded.quote,relation=excluded.relation,target_id=excluded.target_id""",
                (
                    domain_id,
                    entry["kind"],
                    entry["id"],
                    evidence["source_id"],
                    evidence["sha256"],
                    evidence["locator"],
                    evidence["quote"],
                    evidence["relation"],
                    evidence["target_id"],
                ),
            )
            if "assessment" in after:
                _save_assessment(conn, domain_id, entry["kind"], entry["id"], after["assessment"])
        revision = (
            _advance(
                conn, domain_id, current_revision, "semantic", f"{len(diff)} records · {proposal_id[:12]}"
            )
            if diff
            else current_revision
        )
        conn.execute(
            "UPDATE semantic_proposals SET applied_revision=? WHERE domain_id=? AND id=?",
            (revision, domain_id, proposal_id),
        )
        return {
            "domain": self.store._visible_domain(conn, domain_id),
            "applied_revision": revision,
            "already_applied": False,
            "changed": len(diff),
        }


def _check_assessments(records):
    pairs = set()
    for (kind, record_id), item in records.items():
        assessment = item.get("assessment")
        if assessment is None:
            continue
        checked = FeatureAssessment.model_validate(assessment)
        ev = item.get("evidence") or {}
        facet = ev.get("target_id")
        subject = records.get(("taxonomy", checked.subject_id)) or {}
        feature = records.get(("taxonomy", facet)) or {}
        if (kind != "taxonomy" or ev.get("relation") != "broader"
                or not subject.get("evidence") or not feature.get("evidence")
                or subject.get("assessment") or feature.get("assessment")
                or len({record_id, facet, checked.subject_id}) != 3):
            raise ValueError("An assessment needs a distinct subject and feature from this domain's taxonomy.")
        pair = (checked.subject_id, facet)
        if pair in pairs:
            raise ValueError("A subject already has an assessment for this feature. Edit its existing record.")
        pairs.add(pair)


def _save_assessment(conn, domain_id, kind, record_id, value):
    if value is None:
        conn.execute("DELETE FROM feature_assessments WHERE domain_id=? AND kind=? AND id=?",
                     (domain_id, kind, record_id))
    else:
        conn.execute("""INSERT INTO feature_assessments VALUES (?,?,?,?,?)
                        ON CONFLICT(domain_id,kind,id) DO UPDATE SET
                        subject_id=excluded.subject_id,state=excluded.state""",
                     (domain_id, kind, record_id, value["subject_id"], value["state"]))


def _check_hierarchy(items, planned):
    graph = {
        key: item["evidence"].get("target_id") for key, item in items.items() if item["origin"] == "semantic"
    }
    graph.update({key: after["evidence"]["target_id"] for key, after in planned.items()})
    for start in planned:
        node = start
        seen = set()
        while graph.get(node):
            if node in seen:
                raise ValueError("This semantic relationship would create a cycle.")
            seen.add(node)
            node = (node[0], graph[node])
            if node not in graph:
                raise ValueError("The target must be a semantic record in the same category and domain.")
