"""Editorial approval of an identified version of content in one catalog domain."""

import json
import unicodedata
from collections import Counter, defaultdict

from . import domain_ontology, domains
from .domain_glossary_support import glossary_support_rows
from .domain_schema_review import relation_key, schema_model, source_relation_witnesses
from .domain_semantics import _advance, _json, _sha
from . import domain_approval_values as values

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_approval_proposals (
  domain_id TEXT NOT NULL REFERENCES domains(id), id TEXT NOT NULL, base_revision INTEGER NOT NULL,
  decision TEXT NOT NULL, applied_revision INTEGER, PRIMARY KEY(domain_id,id)
);
CREATE TABLE IF NOT EXISTS content_approvals (
  domain_id TEXT NOT NULL, content_key TEXT NOT NULL, digest TEXT NOT NULL, proposal_id TEXT NOT NULL,
  approved_revision INTEGER NOT NULL, invalidated_revision INTEGER, PRIMARY KEY(domain_id,content_key),
  FOREIGN KEY(domain_id,proposal_id) REFERENCES content_approval_proposals(domain_id,id)
);
CREATE TABLE IF NOT EXISTS content_approval_baselines (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), base_revision INTEGER NOT NULL, proposal_id TEXT NOT NULL,
  FOREIGN KEY(domain_id,proposal_id) REFERENCES content_approval_proposals(domain_id,id)
);
CREATE TABLE IF NOT EXISTS content_approval_updates (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), revision INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS content_approved_values (
  domain_id TEXT NOT NULL REFERENCES domains(id), content_key TEXT NOT NULL, approved_revision INTEGER NOT NULL,
  digest TEXT, value BLOB, PRIMARY KEY(domain_id,content_key,approved_revision)
);
CREATE TRIGGER IF NOT EXISTS review_changed_domain AFTER INSERT ON history
WHEN EXISTS(SELECT 1 FROM content_approvals WHERE domain_id=NEW.domain_id AND invalidated_revision IS NULL)
BEGIN
  INSERT INTO content_approval_updates VALUES(NEW.domain_id,NEW.revision)
    ON CONFLICT(domain_id) DO UPDATE SET revision=excluded.revision;
END;
"""


def status_for(snapshot, key):
    review = snapshot.get("content_review") or {}
    if review.get("domain_id") != snapshot["domain"]["id"] or review.get("revision") != snapshot["domain"]["revision"]:
        return "pending"
    return review.get("entries", {}).get(key, {}).get("status", "pending")


def _pin(value):
    return {k: value[k] for k in ("source_id", "sha256", "locator", "quote", "url") if value.get(k)}


def _content(key, category, label, description, value, *, topic_id=None, evidence=()):
    pins = list({_json(p): p for p in evidence if p}.values())
    row = dict(key=key, category=category, label=label, description=description or "",
               is_definition=category in {"glossary", "taxonomy", "ontology", "concept", "category"},
               is_context=category == "context", content_sha256=_sha(_json(value)),
               source_ids=sorted({p["source_id"] for p in pins if p.get("source_id")}), evidence=pins, _value=value)
    if topic_id:
        row["topic_id"] = topic_id
    return row


def _record_rows(domain, items, support_rows=()):
    claims = defaultdict(list)
    for claim in support_rows:
        claims[claim["term_id"]].append({k: v for k, v in claim.items() if k != "reviewed_revision"})
    if domain.get("description"):
        yield _content("domain/description", "context", domain["title"], domain["description"],
                       [domain["title"], domain["description"]])
    for item in items:
        if item.get("domain_id") != domain["id"]:
            raise ValueError("The review contains an item from another domain.")
        kind, ident = item["kind"], item["id"]
        record = dict(item)
        evidence = [_pin(item.get("evidence") or {})]
        document = item.get("document")
        if document:
            record["document"] = {k: v for k, v in document.items() if k != "fetched_at"}
            evidence.append(_pin(document))
        support = claims.get(ident, []) if kind == "glossary" else []
        evidence.extend(_pin(w) for c in support for w in c["witnesses"])
        entry = _content("record/" + kind + "/" + ident, kind, item["title"], item.get("description", ""),
                         [record, support], evidence=evidence)
        if kind == "taxonomy" and (item.get("assessment") or
                                   item.get("subtype") in {"Evidence note", "Feature assessment", "Product profile"}):
            entry["is_definition"] = False
        yield entry


def _topic_rows(bundle):
    topic = bundle["topic_id"]
    prefix = f"topic/{topic}/"
    model = bundle["model"]
    schema = schema_model(bundle)
    nodes = {n["id"]: n for n in schema["concepts"]}
    versions = {s["source_id"]: s["sha256"] for s in bundle["sources"]}
    local = {(s["source_id"], n["id"]): n for s in bundle["sources"] for n in s["concepts"]}
    mappings = defaultdict(list)
    for mapping in model["mappings"]:
        if mapping["canonical_id"] in nodes:
            sid = mapping["source_id"]
            native = local[sid, mapping["local_id"]]
            pin = _pin({**native, "source_id": sid, "sha256": versions[sid]})
            mappings[mapping["canonical_id"]].append([mapping, native, pin])
    yield _content(prefix + "analysis", "analysis", model["title"], model.get("scope"),
                   [model, bundle["sources"], bundle.get("subjects"), bundle.get("patterns")], topic_id=topic,
                   evidence=[{"source_id": sid, "sha256": sha} for sid, sha in versions.items()])
    if model.get("scope"):
        yield _content(prefix + "scope", "context", model["title"], model["scope"],
                       [model["title"], model["scope"]], topic_id=topic)
    for key, node in nodes.items():
        decisions = sorted(mappings[key], key=_json)
        yield _content(prefix + "concept/" + key, "concept", node["label"], node["definition"],
                       [node, decisions], topic_id=topic, evidence=[pin for _, _, pin in decisions])
    assertions = source_relation_witnesses(bundle)
    for edge in schema["relations"]:
        a, predicate, z = relation_key(edge)
        witnesses = [assertions[(r["source_id"], *relation_key(r))] for r in edge["evidence"]
                     if (r["source_id"], *relation_key(r)) in assertions]
        label = f'{nodes[a]["label"]} → {predicate} → {nodes[z]["label"]}'
        yield _content(prefix + "relation/" + "/".join((a, predicate, z)), "relation", label,
                       witnesses[0]["quote"] if witnesses else "",
                       [nodes[a], predicate, nodes[z], edge, sorted(witnesses, key=_json)], topic_id=topic,
                       evidence=[_pin(w) for w in witnesses])
    for group in schema.get("report_groups", []):
        yield _content(prefix + "category/" + group["id"], "category", group["label"], group["definition"],
                       [group, [nodes[k] for k in group["concepts"]]], topic_id=topic)


def _inventory(conn, store, domain, items=None):
    if items is None:
        records = conn.execute("SELECT * FROM items WHERE domain_id=? ORDER BY kind,title,id", (domain["id"],))
        items = store.semantic.with_evidence(conn, domain["id"], [dict(r) for r in records])
    entries = list(_record_rows(domain, items, glossary_support_rows(conn, domain["id"])))
    for topic in domain_ontology.current_ontology_models(conn, domain["id"]).values():
        entries.extend(_topic_rows(topic))
    return {r["key"]: r for r in entries}


def migrate_values(store):
    """Backfill old approvals only from material that reproduces the digest recorded at approval."""
    missing = """SELECT a.domain_id,a.content_key,a.approved_revision,a.digest FROM content_approvals a
        LEFT JOIN content_approved_values v ON v.domain_id=a.domain_id AND v.content_key=a.content_key
        AND v.approved_revision=a.approved_revision WHERE v.content_key IS NULL"""
    with store._transaction() as conn:
        if not conn.execute(missing + " LIMIT 1").fetchone():
            return
    from .domain_glossary_export import glossary_entries
    with store._transaction(write=True) as conn:
        by_domain = defaultdict(dict)
        for row in conn.execute(missing):
            by_domain[row["domain_id"]][row["content_key"]] = row
        for did, waiting in by_domain.items():
            domain = store._summary(conn, did)
            current = _inventory(conn, store, domain)
            models = domain_ontology.current_ontology_models(conn, did)
            glossary = glossary_entries(conn, did) if any(k.startswith("record/glossary/") for k in waiting) else {}

            def recover(candidates, attachments):
                for item in candidates:
                    key = item["key"]
                    approval = waiting.get(key)
                    if approval is not None and item["content_sha256"] == approval["digest"]:
                        values.save(conn, did, key, approval["approved_revision"], approval["digest"],
                                    item, attachments(item))
                        del waiting[key]

            recover(current.values(), lambda r: values.attachment_for(r, glossary, models))
            if waiting:
                released = conn.execute("SELECT snapshot FROM releases WHERE domain_id=?", (did,)).fetchone()
                if released:
                    snap = json.loads(released[0])
                    if snap.get("domain", {}).get("id") == did:
                        recover(_record_rows(snap["domain"], snap["items"], snap.get("glossary_support", [])),
                                lambda r: None)
            if any(k.startswith("topic/") for k in waiting):
                for historical in conn.execute("SELECT bundle FROM ontology_analyses WHERE domain_id=? ORDER BY revision DESC", (did,)):
                    bundle = json.loads(historical[0])
                    recover(_topic_rows(bundle), lambda r: values.attachment_for(r, {}, {bundle["topic_id"]: bundle}))
                    if not any(k.startswith("topic/") for k in waiting):
                        break
            for key, approval in waiting.items():
                values.save(conn, did, key, approval["approved_revision"], approval["digest"])


def finish_changes(conn, store):
    """Invalidate changed approvals in the same transaction as the edit, including edit and revert."""
    for change in conn.execute("SELECT * FROM content_approval_updates").fetchall():
        domain = store._summary(conn, change["domain_id"])
        current = _inventory(conn, store, domain)
        approved = conn.execute(
            "SELECT content_key,digest FROM content_approvals WHERE domain_id=? AND invalidated_revision IS NULL",
            (domain["id"],),
        )
        stale = [(change["revision"], domain["id"], key) for key, digest in approved
                 if current.get(key, {}).get("content_sha256") != digest]
        conn.executemany("UPDATE content_approvals SET invalidated_revision=? WHERE domain_id=? AND content_key=?", stale)
        conn.execute("DELETE FROM content_approval_updates WHERE domain_id=?", (domain["id"],))


def _counts(rows):
    values = Counter(r["status"] for r in rows)
    return {s: values[s] for s in ("approved", "pending")}


def _summary(domain, rows, baseline_revision):
    context = _counts(r for r in rows.values() if r["is_context"])
    context["status"] = "pending" if context["pending"] else ("approved" if context["approved"] else "empty")
    return dict(domain_id=domain["id"], revision=domain["revision"], baseline_revision=baseline_revision,
                counts=_counts(rows.values()), definitions=_counts(r for r in rows.values() if r["is_definition"]),
                context=context, by_kind={k: _counts(r for r in rows.values() if r["category"] == k)
                                          for k in sorted({r["category"] for r in rows.values()})},
                change_counts=values.change_counts(rows.values()), entries=rows)


def content_review(snapshot):
    """A historical snapshot without recorded decisions begins with pending content."""
    domain = snapshot["domain"]
    saved = snapshot.get("content_review")
    if saved is not None:
        if (saved["domain_id"], saved["revision"]) != (domain["id"], domain["revision"]):
            raise ValueError("The content approval index belongs to another domain or revision.")
        return saved
    rows = list(_record_rows(domain, snapshot.get("items", ()), snapshot.get("glossary_support", ())))
    for topic_id, bundle in snapshot.get("ontology_models", {}).items():
        if (bundle["domain_id"], bundle["topic_id"]) != (domain["id"], topic_id):
            raise ValueError("The topic approval index belongs to another domain or topic.")
        rows.extend(_topic_rows(bundle))
    for row in rows:
        row.update(status="pending", reason="not_reviewed", approved_revision=None, change="added")
        del row["evidence"], row["description"], row["_value"]
    return _summary(domain, {r["key"]: r for r in rows}, None)


def approval_snapshot(conn, store, domain, items=None, *, detailed=False, compact=False, restorations=None):
    did = domain["id"]
    rows = _inventory(conn, store, domain, items)
    prior = conn.execute(
        """SELECT a.*,p.base_revision,json_extract(p.decision,'$.reviewer') reviewer,
                  json_extract(p.decision,'$.note') note,h.at AS reviewed_at
           FROM content_approvals a JOIN content_approval_proposals p ON p.domain_id=a.domain_id AND p.id=a.proposal_id
           JOIN history h ON h.domain_id=a.domain_id AND h.revision=a.approved_revision WHERE a.domain_id=?""", (did,)
    )
    approvals = {r["content_key"]: r for r in prior}
    for key in rows.keys() | approvals.keys():
        item = rows.get(key)
        prev = approvals.get(key)
        valid = prev is not None and item is not None and prev["digest"] == item["content_sha256"] and prev["invalidated_revision"] is None
        change = None if valid else ("added" if prev is None else "deleted" if item is None else "modified")
        archived = None
        if prev and not valid and (detailed or item is None or restorations is not None):
            archived = values.read(conn, did, key, prev["approved_revision"], prev["digest"])
        if item is None:
            item = values.missing_row(key, archived)
            item["content_sha256"] = None
            rows[key] = item
        if change:
            item["change"] = change
            if detailed:
                before = values.display(archived["row"]) if archived else None
                after = values.display(item) if change != "deleted" else None
                item.update(values.sides(item, change, before, after, archived["row"] if archived else None))
            if archived and restorations is not None:
                restorations[key] = archived
        item.update(status="approved" if valid else "pending", reason="approved" if valid else
                    ("removed" if change == "deleted" else "content_changed" if prev else "not_reviewed"),
                    approved_revision=prev["approved_revision"] if valid else None)
        item.pop("_value", None)
        if prev:
            item.update(reviewer=prev["reviewer"], note=prev["note"], reviewed_at=prev["reviewed_at"],
                        last_approved_revision=prev["approved_revision"], reviewed_revision=prev["base_revision"],
                        proposal_id=prev["proposal_id"], last_approved_sha256=prev["digest"])
        if not detailed:
            del item["evidence"], item["description"]
    baseline = conn.execute("SELECT base_revision FROM content_approval_baselines WHERE domain_id=?", (did,)).fetchone()
    result = _summary(domain, rows, baseline[0] if baseline else None)
    if compact:
        # The workspace and PDF projection need only status by key. The paged
        # review and approval preview expose evidence and provenance on demand.
        result["entries"] = {key: {k: row[k] for k in ("status", "change") if k in row} for key, row in rows.items()}
    return result


def review_domain_content(store, domain_id, expected_revision=None, status="", kind="", offset=0, limit=25, change="", query=""):
    """Page through one current domain; approval details identify the exact reviewed content and source pins."""
    if not isinstance(query, str) or len(query) > 160:
        raise ValueError("Search review titles and identifiers with up to 160 characters.")
    if status not in ("", "all", "approved", "pending") or kind not in (
        "", "all", "definition", "context", *domains.KINDS, "concept", "relation", "analysis", "category",
    ) or change not in ("", "all", "added", "modified", "deleted"):
        raise ValueError("Unknown content approval filter.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Provide a nonnegative offset and a limit between 1 and 100.")
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        if expected_revision is not None:
            domains._revision(domain, expected_revision)
        result = approval_snapshot(conn, store, domain, detailed=True)
    rows = sorted(result.pop("entries").values(), key=lambda r: (r["status"] != "pending", r["label"].casefold(), r["key"]))
    rows = [r for r in rows if status in ("", "all", r["status"]) and change in ("", "all", r.get("change")) and (
        kind in ("", "all", r["category"]) or kind == "definition" and r["is_definition"])]
    if query:
        def folded(text):
            return unicodedata.normalize("NFC", text).casefold()

        needle = folded(query)
        rows = [r for r in rows if needle in folded(r["label"]) or needle in folded(r["key"])]
    return {**result, **({"query": query} if query else {}), "rows": rows[offset:offset+limit],
            "total": len(rows), "offset": offset, "limit": limit}


def _delta(domain, review, rows):
    return dict(domain_id=domain["id"], revision=domain["revision"], baseline_revision=review["baseline_revision"],
                counts=values.change_counts(rows), rows=sorted(rows, key=lambda r: (r["category"], r["label"].casefold(), r["key"])))


def snapshot_approval_delta(snapshot):
    """Build the changes visible in an exported snapshot, distinguishing unknown legacy provenance."""
    domain = snapshot["domain"]
    existing = snapshot.get("approval_delta")
    if existing is not None:
        if (existing["domain_id"], existing["revision"]) != (domain["id"], domain["revision"]):
            raise ValueError("The approval delta belongs to another domain or revision.")
        return existing
    review = content_review(snapshot)
    inventory = {r["key"]: r for r in _record_rows(domain, snapshot.get("items", ()), snapshot.get("glossary_support", ()))}
    for tid, bundle in snapshot.get("ontology_models", {}).items():
        if bundle["domain_id"] != domain["id"] or bundle["topic_id"] != tid:
            raise ValueError("The topic belongs to another domain or topic.")
        inventory.update((r["key"], r) for r in _topic_rows(bundle))
    rows = []
    for key, entry in review["entries"].items():
        if entry["status"] != "pending":
            continue
        change = entry.get("change")
        if not change:
            if entry.get("reason") == "not_reviewed" or review["baseline_revision"] is None:
                change = "added"
            elif entry.get("reason") == "content_changed":
                change = "modified"
            else:
                change = "unknown"
        item = inventory.get(key) or values.missing_row(key, None)
        current = values.display(item) if "_value" in item and change != "deleted" else None
        row = {k: v for k, v in item.items() if k != "_value"}
        row.update(entry)
        row.update(values.sides(row, change, entry.get("before"), entry.get("after", current)))
        if "changed_fields" in entry:
            row["changed_fields"] = entry["changed_fields"]
        rows.append(row)
    return _delta(domain, review, rows)


def attach_approval_delta(conn, store, snapshot):
    """Load prior versions and proposals from the same transaction as the report snapshot."""
    domain = snapshot["domain"]
    did = domain["id"]
    restorations = {}
    review = approval_snapshot(conn, store, domain, snapshot["items"], detailed=True, restorations=restorations)
    changes = [r for r in review["entries"].values() if r["status"] == "pending"]
    snapshot["approval_delta"] = _delta(domain, review, changes)
    old = {}
    for key, body in restorations.items():
        row = body["row"]
        raw = row["_value"]
        if key.startswith("record/"):
            old[key] = {"record": raw[0], "glossary_entry": body["attachment"]}
        elif key == "domain/description" or key.endswith("/scope"):
            old[key] = {"title": raw[0], "description": raw[1]}
        elif row["category"] == "analysis" and body.get("attachment"):
            tid = row["topic_id"]
            version = conn.execute("SELECT bundle FROM ontology_analyses WHERE domain_id=? AND topic_id=? AND revision=?",
                                   (did, tid, body["attachment"]["analysis_revision"])).fetchone()
            if not version:
                continue
            bundle = json.loads(version[0])
            if bundle["domain_id"] != did or bundle["topic_id"] != tid:
                raise ValueError("The archived analysis belongs to a different topic or domain.")
            archived = {v["key"]: v["content_sha256"] for v in _topic_rows(bundle)}
            prior = {r["content_key"]: r["digest"] for r in conn.execute(
                "SELECT content_key,digest FROM content_approvals WHERE domain_id=? AND content_key LIKE ?",
                (did, f"topic/{tid}/%"))}
            # A combined graph must reproduce every individually approved component. If independent
            # decisions diverge, the renderer retains its scoped projection instead of mixing versions.
            if archived == prior:
                from .domain_source_vocabulary import source_vocabulary
                old[key] = {"bundle": bundle, "keys": sorted(archived), "vocabulary": source_vocabulary(bundle, conn)}
    snapshot["_approved_projection"] = {"domain_id": did, "revision": domain["revision"], "entries": old}
    return snapshot["approval_delta"]


def approved_content_base(snapshot):
    """Restore the verified historical values used by an approved-only edition."""
    proof = snapshot.get("_approved_projection")
    if not proof:
        return snapshot, set()
    domain = dict(snapshot["domain"])
    if (proof["domain_id"], proof["revision"]) != (domain["id"], domain["revision"]):
        raise ValueError("The approved projection belongs to another domain or revision.")
    entries = proof["entries"]
    if not entries:
        return snapshot, set()
    restored = set()
    records = {"record/{kind}/{id}".format(**r): r for r in snapshot["items"]}
    glossary = dict(snapshot.get("glossary_evidence", {}))
    witnesses = dict(snapshot.get("catalog_class_witnesses", {}))
    models = dict(snapshot.get("ontology_models", {}))
    vocabularies = dict(snapshot.get("source_vocabularies", {}))
    for key, historic in sorted(entries.items()):
        if "record" in historic:
            record = historic["record"]
            if record["domain_id"] != domain["id"] or key != "record/{kind}/{id}".format(**record):
                raise ValueError("The approved record belongs to another domain or key.")
            records[key] = record
            if record["kind"] == "glossary":
                glossary.pop(record["id"], None)
                if historic["glossary_entry"]:
                    glossary[record["id"]] = historic["glossary_entry"]
            if record["kind"] == "ontology":
                witnesses.pop(record["id"], None)
            restored.add(key)
        elif key == "domain/description":
            domain.update(title=historic["title"], description=historic["description"])
            restored.add(key)
        elif "bundle" in historic:
            tid = historic["bundle"]["topic_id"]
            models[tid] = historic["bundle"]
            vocabularies[tid] = historic["vocabulary"]
            restored.update(historic["keys"])
        elif key.endswith("/scope") and (tid := key.split("/")[1]) in models:
            bundle = models[tid]
            models[tid] = {**bundle, "model": {**bundle["model"], "scope": historic["description"], "title": historic["title"]}}
            restored.add(key)
    return {**snapshot, "domain": domain, "items": sorted(records.values(), key=lambda r: (r["kind"], r["title"], r["id"])),
            "glossary_evidence": glossary, "catalog_class_witnesses": witnesses,
            "ontology_models": models, "source_vocabularies": vocabularies}, restored


def preview_domain_approval(store, domain_id, expected_revision, keys=None, baseline=False, reviewer="", note=""):
    reviewer = domains._string(reviewer, "reviewer", 256)
    note = domains._string(note, "note", 4096)
    if type(baseline) is not bool or (baseline and keys is not None) or (not baseline and not keys):
        raise ValueError("Select content keys or explicitly request the complete baseline for this revision.")
    if keys is not None and (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
                             or len(keys) != len(set(keys))):
        raise ValueError("Provide distinct content keys from this domain.")
    with store._transaction(write=True) as conn:
        domain = store._summary(conn, domain_id)
        domains._revision(domain, expected_revision)
        snapshot = approval_snapshot(conn, store, domain, detailed=not baseline)
        if baseline and snapshot["baseline_revision"] is not None:
            raise ValueError("The domain already has an approval baseline. Select individual content keys.")
        entries = snapshot["entries"]
        if keys is not None and set(keys) - entries.keys():
            raise ValueError("One or more content keys are absent from this domain.")
        selected = sorted(entries if baseline else keys)
        changes = [entries[k] for k in selected if entries[k]["status"] == "pending"]
        if not changes and not baseline:
            raise ValueError("The selected content is already approved.")
        decision = dict(baseline=baseline, reviewer=reviewer, note=note, versions={
            r["key"]: r["content_sha256"] for r in changes if r["change"] != "deleted"})
        removed = {r["key"]: r["last_approved_sha256"] for r in changes if r["change"] == "deleted"}
        if removed:
            decision["removals"] = removed
        proposal_id = _sha(_json([domain_id, expected_revision, decision]))
        conn.execute("INSERT OR IGNORE INTO content_approval_proposals VALUES(?,?,?,?,NULL)",
                     (domain_id, proposal_id, expected_revision, _json(decision)))
    return dict(domain_id=domain_id, proposal_id=proposal_id, expected_revision=expected_revision, baseline=baseline,
                selected_count=len(changes), changes=changes, reviewer=reviewer, note=note)


def apply_domain_approval(store, domain_id, expected_revision, proposal_id):
    with store._transaction(write=True) as conn:
        domain = store._summary(conn, domain_id)
        proposal = conn.execute("SELECT * FROM content_approval_proposals WHERE domain_id=? AND id=?",
                                (domain_id, proposal_id)).fetchone()
        if not proposal or type(expected_revision) is not int or proposal["base_revision"] != expected_revision:
            raise ValueError("Prepare an approval proposal for this domain and revision.")
        decision = json.loads(proposal["decision"])
        removals = decision.get("removals", {})
        decisions = len(removals) + len(decision["versions"])
        if _sha(_json([domain_id, expected_revision, decision])) != proposal_id:
            raise ValueError("The stored approval proposal differs from its preview.")
        already = proposal["applied_revision"] is not None
        revision = proposal["applied_revision"]
        if not already:
            domains._revision(domain, expected_revision)
            current = _inventory(conn, store, domain)
            if any(current.get(key, {}).get("content_sha256") != h for key, h in decision["versions"].items()):
                raise ValueError("The selected content changed after preview.")
            for key, digest in removals.items():
                match = conn.execute("SELECT digest FROM content_approvals WHERE domain_id=? AND content_key=?",
                                     (domain_id, key)).fetchone()
                if key in current or not match or match[0] != digest:
                    raise ValueError("The proposed deletion changed after preview.")
            revision = _advance(conn, domain_id, expected_revision, "approve_content",
                                _json({"proposal_id": proposal_id, "reviewer": decision["reviewer"],
                                       "baseline": decision["baseline"], "approved": decisions}))
            conn.executemany(
                """INSERT INTO content_approvals VALUES(?,?,?,?,?,NULL) ON CONFLICT(domain_id,content_key)
                   DO UPDATE SET digest=excluded.digest,proposal_id=excluded.proposal_id,
                     approved_revision=excluded.approved_revision,invalidated_revision=NULL""",
                [(domain_id, k, h, proposal_id, revision) for k, h in decision["versions"].items()],
            )
            from .domain_glossary_export import glossary_entries
            selected = [current[key] for key in decision["versions"]]
            glossary = glossary_entries(conn, domain_id) if any(r["category"] == "glossary" for r in selected) else {}
            models = domain_ontology.current_ontology_models(conn, domain_id) if any(r["category"] == "analysis" for r in selected) else {}
            for row in selected:
                values.save(conn, domain_id, row["key"], revision, row["content_sha256"], row,
                            values.attachment_for(row, glossary, models))
            for key in removals:
                conn.execute("DELETE FROM content_approvals WHERE domain_id=? AND content_key=?", (domain_id, key))
                values.save(conn, domain_id, key, revision, None)
            if decision["baseline"]:
                conn.execute("INSERT INTO content_approval_baselines VALUES(?,?,?)", (domain_id, expected_revision, proposal_id))
            conn.execute("UPDATE content_approval_proposals SET applied_revision=? WHERE domain_id=? AND id=?",
                         (revision, domain_id, proposal_id))
        return dict(domain_id=domain_id, revision=domain["revision"] if already else revision, applied_revision=revision,
                    already_applied=already, approved_count=decisions, proposal_id=proposal_id,
                    baseline_revision=expected_revision if decision["baseline"] else None)
