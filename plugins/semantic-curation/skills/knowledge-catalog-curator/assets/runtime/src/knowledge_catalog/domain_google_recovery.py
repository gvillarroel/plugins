"""Discover interrupted local commits and recover only the selected, remotely completed Google publication."""

import json
import re

from . import domain_google_completion as completion
from . import domain_home, domain_provider
from .domain_google_proof import storage_evidence
from .gcp import CatalogError

PREFIX = "pending-completion/"


def _digest(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def _home(domain, project, location):
    if domain_home.coordinates(project, location) != (domain["project"], domain["location"]):
        raise ValueError("Use the selected domain's registered GCP project and location.")


def checked_stage(current, target, step, raw):
    staged = json.loads(raw)
    if (not isinstance(staged, dict) or not isinstance(staged.get("receipt"), dict)
            or not isinstance(staged.get("source"), dict) or type(staged["source"].get("revision")) is not int):
        raise ValueError("The local staging record is incomplete.")
    receipt = staged["receipt"]
    if (receipt.get("scope_mode") not in ("entry_group", "data_domain")
            or receipt.get("completion_protocol") != completion.VERSION or not _digest(receipt.get("confirmation"))
            or step != PREFIX + receipt["confirmation"] or target != (receipt.get("binding") or receipt.get("entry_group"))):
        raise ValueError("The staged completion belongs to a different publication.")
    completion.checked_owner(current, staged["source"], receipt)
    _home(current, *domain_home.receipt_home(receipt))
    if (receipt["scope_mode"] == "data_domain" and current["binding"]
            and (receipt.get("binding"), receipt.get("uid")) != (current["binding"], current["google_uid"])):
        raise ValueError("The staged Google identity differs from this domain's registered binding.")
    storage_evidence(receipt, {**current, "binding": receipt.get("binding", current["binding"])})
    return staged


def _candidate(receipt):
    uid = receipt["entry_group_uid"] if receipt["scope_mode"] == "entry_group" else receipt["uid"]
    if not isinstance(uid, str) or not uid.strip() or len(uid) > 256:
        raise ValueError("The staged publication lacks its exact scope UID.")
    return {"domain_id": receipt["domain_id"], "project": receipt["project"], "location": receipt["location"],
            "revision": receipt["revision"], "scope_mode": receipt["scope_mode"], "scope_uid": uid,
            "resource": receipt["resource"], "confirmation": receipt["confirmation"]}


def pending_page(conn, domain, limit, after_revision=None, after_confirmation=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Select a recovery page size from 1 to 100.")
    cursor = None
    if after_revision is not None or after_confirmation is not None:
        if type(after_revision) is not int or after_revision < 1 or not _digest(after_confirmation):
            raise ValueError("Use the revision and confirmation from the next page.")
        cursor = (-after_revision, after_confirmation)
    rows = conn.execute(
        """SELECT binding,step,value FROM google_import_receipts WHERE domain_id=? AND step LIKE 'pending-completion/%'
           ORDER BY CASE WHEN json_valid(value) THEN json_extract(value,'$.receipt.revision') END DESC, step, binding""",
        (domain["id"],))
    total, invalid, available = 0, 0, 0
    candidates = []
    for target, step, raw in rows:
        try:
            candidate = _candidate(checked_stage(domain, target, step, raw)["receipt"])
        except (TypeError, ValueError, KeyError, CatalogError):
            invalid += 1
            continue
        total += 1
        order = (-candidate["revision"], candidate["confirmation"])
        if cursor is not None and order <= cursor:
            continue
        available += 1
        if len(candidates) < limit:
            args = {"domain_id": domain["id"], "project": domain["project"], "location": domain["location"],
                    "expected_revision": candidate["revision"], "expected_scope_uid": candidate["scope_uid"],
                    "expected_confirmation": candidate["confirmation"]}
            candidates.append({**candidate, "action": {"tool": "recover_google_publication", "arguments": args}})
    page = {"total": total, "candidates": candidates}
    if invalid:
        page["unverified_count"] = invalid
    if available > len(candidates):
        last = candidates[-1]
        page["next_page"] = {"tool": "list_google_publication_recoveries", "arguments": {
            "domain_id": domain["id"], "project": domain["project"], "location": domain["location"], "limit": limit,
            "after_revision": last["revision"], "after_confirmation": last["confirmation"]}}
    return page


def list_recoveries(store, domain_id, project, location, limit=25, after_revision=None, after_confirmation=None):
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        _home(domain, project, location)
        return {"domain_id": domain_id, "project": project, "location": location,
                **pending_page(conn, domain, limit, after_revision, after_confirmation)}


def recover_publication(store, domain_id, project, location, expected_revision, expected_scope_uid,
                        expected_confirmation, *, session=None):
    from .domain_google_query import _NoPublication, _receipt_for_domain

    if type(expected_revision) is not int or expected_revision < 1 or not _digest(expected_confirmation):
        raise ValueError("Select a positive snapshot revision and its complete confirmation digest.")
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        _home(domain, project, location)
        try:
            receipt = _receipt_for_domain(conn, domain, expected_revision, expected_confirmation=expected_confirmation)
        except _NoPublication:
            receipt = None
        if receipt is None:
            step = PREFIX + expected_confirmation
            rows = conn.execute("SELECT binding,value FROM google_import_receipts WHERE domain_id=? AND step=?",
                                (domain_id, step)).fetchall()
            if len(rows) != 1:
                raise ValueError("Select an exact interrupted publication listed for this domain.")
            staged = checked_stage(domain, rows[0][0], step, rows[0][1])
            candidate = _candidate(staged["receipt"])
        else:
            if receipt.get("completion_protocol") != completion.VERSION:
                raise ValueError("This publication predates the Google completion marker.")
            storage_evidence(receipt, domain)
            candidate = _candidate(receipt)
        if candidate["revision"] != expected_revision or candidate["scope_uid"] != expected_scope_uid:
            raise ValueError("The requested revision or scope UID differs from the selected Google publication.")
        if receipt is not None:
            return {**candidate, "state": "already_recorded", "origin": "registered_publication_receipt"}
    if completion.recover(store, staged, session or domain_provider.google_session(project)) is None:
        return {**candidate, "state": "incomplete", "origin": "google_marker_not_found"}
    return {**candidate, "state": "recovered", "origin": "verified_google_completion_marker"}
