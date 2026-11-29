"""Store exact approved content separately from mutable catalog records and review decisions."""

import json
import zlib
from collections import Counter
from difflib import SequenceMatcher

from .domain_semantics import _json, _sha


def change_counts(rows):
    counts = Counter(row.get("change") for row in rows)
    return {key: counts[key] for key in ("added", "modified", "deleted", "unknown") if key != "unknown" or counts[key]}


def display(row):
    """A readable view of the same raw version used to check the approval digest."""
    key, category = row["key"], row["category"]
    raw = row["_value"]
    attributes = {}
    if key.startswith("record/"):
        record, support = raw
        attributes = {k: v for k, v in record.items() if k not in
                      {"id", "kind", "domain_id", "title", "description", "evidence"} and v not in (None, "", [], {})}
        if record.get("evidence"):
            attributes.update({k: v for k, v in record["evidence"].items() if k not in
                               {"domain_id", "kind", "item_id", "source_id", "sha256", "quote", "locator", "url"}
                               and v not in (None, "", [], {})})
        if support:
            attributes["claims"] = [{"id": c["claim_id"], "question": c["question"],
                                     "witnesses": c["witnesses"]} for c in support]
    elif category == "analysis":
        model, sources, subjects, patterns = raw
        attributes = {"concepts": [c["id"] for c in model["concepts"]],
                      "relations": [[e["from_id"], e["predicate"], e["to_id"]] for e in model["relations"]],
                      "specimens": [s.get("id", "") for s in subjects or []],
                      "questions": model.get("questions", []), "sources": [s["source_id"] for s in sources]}
    elif category == "concept":
        attributes = {"id": raw[0]["id"], "mappings": [m for m, _, _ in raw[1]]}
    elif category == "category":
        attributes = {"id": raw[0]["id"], "members": [node["id"] for node in raw[1]]}
    elif category == "relation":
        attributes = {"subject": raw[0]["id"], "predicate": raw[1], "object": raw[2]["id"]}
    return {**{k: row[k] for k in ("label", "description", "category", "source_ids", "evidence", "content_sha256")},
            "attributes": attributes}


def changed_fields(before, after):
    if not before or not after:
        return []
    fields = ("label", "description", "attributes", "source_ids", "evidence")
    rows = _semantic_changes({k: before.get(k) for k in fields}, {k: after.get(k) for k in fields})
    if not rows and before["content_sha256"] != after["content_sha256"]:
        rows.append({"field": "content_sha256", "before": before["content_sha256"], "after": after["content_sha256"]})
    return rows


def _semantic_tree(row):
    raw = row["_value"]
    if row["category"] == "analysis":
        return dict(zip(("model", "sources", "subjects", "patterns"), raw))
    if row["category"] == "relation":
        return dict(zip(("subject", "predicate", "object", "assertion", "witnesses"), raw))
    if row["category"] == "category":
        return dict(zip(("category", "members"), raw))
    if row["category"] == "concept":
        return {"concept": raw[0], "alignments": [dict(zip(("mapping", "local_concept", "citation"), d),
                                                       source_id=d[0]["source_id"], local_id=d[0]["local_id"]) for d in raw[1]]}
    return None


def _keyed_pair(left, right):
    items = left + right
    if not items or not all(isinstance(r, dict) for r in items):
        return None
    keys = (("source_id", "local_id", "canonical_id"), ("source_id", "local_id"),
            ("source_id", "from_id", "predicate", "to_id"), ("from_id", "predicate", "to_id"),
            ("subject_id", "local_id"), ("source_id", "locator"), ("id",), ("source_id",), ("subject_id",),
            ("predicate",), ("claim_id",), ("locator",))
    for fields in keys:
        if all(all(isinstance(r.get(k), str) and r[k] for k in fields) for r in items):
            groups = [{"/".join(r[k] for k in fields): r for r in group} for group in (left, right)]
            if all(len(index) == len(group) for index, group in zip(groups, (left, right))):
                return groups
    return None


def _semantic_changes(before, after):
    edits = []

    def walk(path, left, right):
        if left == right:
            return
        if isinstance(left, dict) and isinstance(right, dict):
            for k in sorted(left.keys() | right.keys()):
                walk(path + "." + k if path else k, left.get(k), right.get(k))
            return
        if isinstance(left, list) and isinstance(right, list):
            pair = _keyed_pair(left, right)
            if pair:
                for k in sorted(pair[0].keys() | pair[1].keys()):
                    walk(f"{path}[{k}]", pair[0].get(k), pair[1].get(k))
                if pair[0].keys() == pair[1].keys() and list(pair[0]) != list(pair[1]):
                    edits.append({"field": path + ".order", "before": list(pair[0]), "after": list(pair[1])})
                return
            sequence = SequenceMatcher(None, [_json(v) for v in left], [_json(v) for v in right], autojunk=False)
            for operation, a, b, c, d in sequence.get_opcodes():
                if operation == "equal":
                    continue
                if operation == "replace" and b-a == d-c:
                    for offset, (old, new) in enumerate(zip(left[a:b], right[c:d]), a):
                        walk(f"{path}[{offset}]", old, new)
                else:
                    for i in range(a, b):
                        walk(f"{path}[{i}]", left[i], None)
                    for i in range(c, d):
                        walk(f"{path}[{i}]", None, right[i])
            return
        edits.append({"field": path, "before": left, "after": right})

    walk("", before, after)
    return edits


def save(conn, domain_id, key, revision, digest, row=None, attachment=None):
    payload = None
    if row is not None:
        if row["key"] != key or _sha(_json(row["_value"])) != digest:
            raise ValueError("The archived content does not match the reviewed version.")
        body = _json({"row": row, "attachment": attachment})
        envelope = _json({"sha256": _sha(body), "body": body})
        payload = zlib.compress(envelope.encode("utf-8"))
    conn.execute("INSERT INTO content_approved_values VALUES(?,?,?,?,?)",
                 (domain_id, key, revision, digest, payload))


def read(conn, domain_id, key, revision, digest):
    archived = conn.execute("""SELECT digest,value FROM content_approved_values
        WHERE domain_id=? AND content_key=? AND approved_revision=?""", (domain_id, key, revision)).fetchone()
    if not archived or archived["value"] is None:
        return None
    envelope = json.loads(zlib.decompress(archived["value"]))
    if _sha(envelope["body"]) != envelope["sha256"] or archived["digest"] != digest:
        raise ValueError("The historical approval snapshot failed its integrity check.")
    body = json.loads(envelope["body"])
    row = body["row"]
    if row["key"] != key or row["content_sha256"] != digest or _sha(_json(row["_value"])) != digest:
        raise ValueError("The historical content differs from the approved digest.")
    return body


def attachment_for(row, glossary, models):
    if row["category"] == "glossary":
        return glossary.get(row["_value"][0]["id"])
    if row["category"] == "analysis":
        return {"analysis_revision": models[row["topic_id"]]["analysis_revision"]}
    return None


def missing_row(key, archived):
    if archived:
        return dict(archived["row"])
    # In older catalogs only the key and digest may survive. Do not invent a title or earlier text.
    parts = key.split("/")
    kind = parts[1] if parts[0] == "record" else parts[2] if parts[0] == "topic" else "context"
    kind = "context" if kind == "scope" else kind
    return dict(key=key, category=kind, label=key, description="", source_ids=[], evidence=[],
                is_context=kind == "context", is_definition=kind in {"glossary", "ontology", "category", "concept"})


def sides(row, change, before, after, previous=None):
    fields = changed_fields(before, after)
    if previous and after and (prior_tree := _semantic_tree(previous)):
        fields = _semantic_changes(prior_tree, _semantic_tree(row))
    return dict(change=change, before=before, after=after, before_available=bool(before) or change == "added",
                changed_fields=fields)
