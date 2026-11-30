"""Persist the reviewable versions and the approval decisions of one domain revision."""

import json
import re

from . import domain_approval as approval
from . import domain_approval_values as values
from .domain_google_export import _column
from .domain_semantics import _json, _sha
from .gcp import CatalogError

VERSION = "v1"
TABLE = "editorial_content_v1"
HISTORY = "editorial_history_v1"
SCOPE = [_column("domain_id"), _column("revision", "INTEGER")]
SCHEMA = SCOPE + [
    _column("content_key"),
    _column("category"),
    _column("approval_status"),
    _column("change", mode="NULLABLE"),
    _column("label"),
    _column("description"),
    _column("content_sha256", mode="NULLABLE"),
    _column("approved_revision", "INTEGER", "NULLABLE"),
    _column("value_json", mode="NULLABLE"),
    _column("is_definition", "BOOLEAN"),
    _column("is_context", "BOOLEAN"),
]
HISTORY_SCHEMA = SCOPE + [_column("record_type"), _column("payload")]


def content_rows(conn, store, domain):
    """One row per current candidate and per effective approved value, keyed within a domain."""
    did = domain["id"]
    current = approval._inventory(conn, store, domain)
    decisions = {
        r["content_key"]: r for r in conn.execute("SELECT * FROM content_approvals WHERE domain_id=?", (did,))
    }
    rows = []

    def emit(item, status, change, digest, approved_rev):
        rows.append(
            dict(
                domain_id=did,
                revision=domain["revision"],
                content_key=item["key"],
                category=item["category"],
                label=item["label"],
                description=item["description"],
                is_definition=item["is_definition"],
                is_context=item["is_context"],
                approval_status=status,
                change=change,
                content_sha256=digest,
                approved_revision=approved_rev,
                value_json=_json(item["_value"]) if "_value" in item else None,
            )
        )

    for key in sorted(current.keys() | decisions.keys()):
        item, decision = current.get(key), decisions.get(key)
        if decision is None:
            emit(item, "pending", "added", item["content_sha256"], None)
            continue
        digest, approved_rev = decision["digest"], decision["approved_revision"]
        if item and item["content_sha256"] == digest and decision["invalidated_revision"] is None:
            emit(item, "approved", None, digest, approved_rev)
            continue
        archive = values.read(conn, did, key, approved_rev, digest)
        past = values.missing_row(key, archive)
        emit(past, "approved", None, digest, approved_rev)
        if item:
            emit(item, "pending", "modified", item["content_sha256"], None)
        else:
            emit({k: v for k, v in past.items() if k != "_value"}, "pending", "deleted", None, None)
    return rows


def validate_content(rows, revision):
    """Validate the status pair, content digest and disposition of every editorial version."""
    by_key = {}
    for row in rows:
        versions = by_key.setdefault(row["content_key"], {})
        status, change = row["approval_status"], row["change"]
        if not row["content_key"] or status not in {"approved", "pending"} or status in versions:
            raise CatalogError("The editorial table contains a duplicate or unknown review status.")
        versions[status] = row
        approved_rev = row["approved_revision"]
        if status == "approved":
            if change is not None or type(approved_rev) is not int or not 1 <= approved_rev <= revision:
                raise CatalogError("An approved value has an invalid approval revision or change.")
        elif approved_rev is not None or change not in {"added", "modified", "deleted"}:
            raise CatalogError("A pending value has an invalid change.")
        value, digest = row["value_json"], row["content_sha256"]
        if change == "deleted":
            if value is not None or digest is not None:
                raise CatalogError("A pending deletion must be a tombstone.")
        elif not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise CatalogError("An editorial version is missing its content digest.")
        elif value is None and status != "approved":
            raise CatalogError("A pending addition or modification must include its proposed value.")
        elif value is not None and _sha(_json(json.loads(value))) != digest:
            raise CatalogError("The editorial value differs from its approved or proposed digest.")
    for versions in by_key.values():
        pending = versions.get("pending")
        if pending and (pending["change"] == "added") == ("approved" in versions):
            raise CatalogError("The proposed change does not match the presence of an approved value.")


def history_rows(conn, domain):
    """Keep domain metadata, decisions and their exact historical values for an editable restore."""
    did = domain["id"]
    rows = []

    def emit(kind, data):
        rows.append(dict(domain_id=did, revision=domain["revision"], record_type=kind, payload=_json(data)))

    emit("domain", {k: domain[k] for k in ("title", "description", "status")})
    previous = conn.execute(
        "SELECT snapshot FROM releases WHERE domain_id=? AND revision<?", (did, domain["revision"])
    ).fetchone()
    if previous:
        emit("previous_release", json.loads(previous["snapshot"]))
    for kind, sql in (
        (
            "proposal",
            "SELECT id,base_revision,decision,applied_revision FROM content_approval_proposals WHERE domain_id=? AND applied_revision IS NOT NULL ORDER BY id",
        ),
        (
            "event",
            "SELECT revision,action,at,note FROM history WHERE domain_id=? AND action='approve_content' ORDER BY revision",
        ),
        (
            "decision",
            "SELECT content_key,digest,proposal_id,approved_revision,invalidated_revision FROM content_approvals WHERE domain_id=? ORDER BY content_key",
        ),
        ("baseline", "SELECT base_revision,proposal_id FROM content_approval_baselines WHERE domain_id=?"),
    ):
        for row in conn.execute(sql, (did,)):
            emit(kind, dict(row))
    older_topics = set()
    for row in conn.execute(
        """SELECT content_key,approved_revision,digest FROM content_approved_values
                               WHERE domain_id=? ORDER BY content_key,approved_revision""",
        (did,),
    ):
        key, rev, digest = row
        archived = values.read(conn, did, key, rev, digest)
        emit("archived_value", dict(**dict(row), body=archived))
        if archived and archived["row"]["category"] == "analysis" and archived.get("attachment"):
            older_topics.add((archived["row"]["topic_id"], archived["attachment"]["analysis_revision"]))
    for topic, rev in sorted(older_topics):
        row = conn.execute(
            """SELECT bundle FROM ontology_analyses WHERE domain_id=? AND topic_id=? AND revision=?
            AND revision<(SELECT MAX(revision) FROM ontology_analyses WHERE domain_id=? AND topic_id=?)""",
            (did, topic, rev, did, topic),
        ).fetchone()
        if row:
            emit("historical_topic", json.loads(row["bundle"]))
    return rows


def read_history(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["record_type"], []).append(json.loads(row["payload"]))
    if len(groups.get("domain", [])) != 1 or set(groups) - {
        "domain",
        "proposal",
        "event",
        "decision",
        "baseline",
        "archived_value",
        "historical_topic",
        "previous_release",
    }:
        raise CatalogError("The editorial snapshot contains an invalid record type or domain header.")
    return groups


def restore_history(conn, domain_id, revision, groups):
    """Restore approver identity, baseline and archived values inside the caller's transaction."""
    releases = groups.get("previous_release", [])
    if len(releases) > 1:
        raise CatalogError("The editorial snapshot contains duplicate previous releases.")
    for release in releases:
        header = release["domain"]
        rev = header["revision"]
        if (
            header["id"] != domain_id
            or type(rev) is not int
            or not 1 <= rev < revision
            or header["status"] != "published"
            or any(row.get("domain_id") != domain_id for row in release["items"])
            or any(
                bundle.get("domain_id") != domain_id for bundle in release.get("ontology_models", {}).values()
            )
            or (
                "content_review" in release
                and (
                    release["content_review"].get("domain_id") != domain_id
                    or release["content_review"].get("revision") != rev
                )
            )
        ):
            raise CatalogError("A previous release does not belong to this domain revision.")
        conn.execute("INSERT INTO releases VALUES(?,?,?)", (domain_id, rev, _json(release)))
    for p in groups.get("proposal", []):
        if _sha(_json([domain_id, p["base_revision"], json.loads(p["decision"])])) != p["id"]:
            raise CatalogError("An approval proposal does not belong to this domain revision.")
        conn.execute(
            "INSERT INTO content_approval_proposals VALUES(?,?,?,?,?)",
            (domain_id, p["id"], p["base_revision"], p["decision"], p["applied_revision"]),
        )
    for e in groups.get("event", []):
        if e["action"] != "approve_content" or not 1 <= e["revision"] <= revision:
            raise CatalogError("Invalid editorial approval event.")
        conn.execute(
            "INSERT INTO history VALUES(?,?,?,?,?)",
            (domain_id, e["revision"], e["action"], e["at"], e["note"]),
        )
    for a in groups.get("decision", []):
        conn.execute(
            "INSERT INTO content_approvals VALUES(?,?,?,?,?,?)",
            (
                domain_id,
                a["content_key"],
                a["digest"],
                a["proposal_id"],
                a["approved_revision"],
                a["invalidated_revision"],
            ),
        )
    for baseline in groups.get("baseline", []):
        conn.execute(
            "INSERT INTO content_approval_baselines VALUES(?,?,?)",
            (domain_id, baseline["base_revision"], baseline["proposal_id"]),
        )
    for a in groups.get("archived_value", []):
        b = a["body"] or {}
        values.save(
            conn,
            domain_id,
            a["content_key"],
            a["approved_revision"],
            a["digest"],
            b.get("row"),
            b.get("attachment"),
        )
    for model in groups.get("historical_topic", []):
        top = conn.execute(
            "SELECT MAX(revision) FROM ontology_analyses WHERE domain_id=? AND topic_id=?",
            (domain_id, model["topic_id"]),
        ).fetchone()[0]
        if model["domain_id"] != domain_id or not top or not 1 <= model["analysis_revision"] < top:
            raise CatalogError("A historical ontology does not belong to the restored domain and topic.")
        conn.execute(
            "INSERT INTO ontology_analyses VALUES(?,?,?,?,?)",
            (domain_id, model["topic_id"], model["analysis_revision"], model["model"]["title"], _json(model)),
        )
