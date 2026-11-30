"""Synchronize saved edits from one explicitly selected editorial domain to Google."""

import argparse
import json
import os
import sys
import time

from . import domain_home
from .domain_google_import import import_google
from .domain_google_proof import storage_evidence
from .domain_google_query import _NoPublication, _receipt_for_domain
from .domains import DomainStore, _id, domain_path

SCHEMA = """CREATE TABLE IF NOT EXISTS google_sync_checkpoints (
    domain_id TEXT NOT NULL REFERENCES domains(id), project TEXT NOT NULL, location TEXT NOT NULL,
    scope_mode TEXT NOT NULL, native_entries INTEGER NOT NULL, requested_revision INTEGER NOT NULL,
    completed_revision INTEGER, state TEXT NOT NULL, last_error TEXT, completed_confirmation TEXT,
    PRIMARY KEY(domain_id,project,location,scope_mode,native_entries)
)"""
TRIGGER = """CREATE TRIGGER IF NOT EXISTS mark_google_sync_pending AFTER UPDATE OF revision ON domains
    WHEN NEW.revision<>OLD.revision BEGIN
      UPDATE google_sync_checkpoints SET requested_revision=NEW.revision,state='pending',last_error=NULL
      WHERE domain_id=NEW.id;
    END"""
WHERE = "domain_id=? AND project=? AND location=? AND scope_mode=? AND native_entries=?"


def current_state(conn, key):
    return dict(conn.execute("SELECT * FROM google_sync_checkpoints WHERE " + WHERE, key).fetchone())


def _checkpoint_receipt(conn, store, key, revision, confirmation):
    domain_id, project, location, mode, native = key
    domain = store._summary(conn, domain_id)
    try:
        receipt = _receipt_for_domain(conn, domain, revision, expected_confirmation=confirmation)
    except _NoPublication:
        raise ValueError("The synchronized checkpoint has no matching registered completion for this domain and revision.") from None
    storage_evidence(receipt, domain)
    if (domain_home.receipt_home(receipt) != (project, location)
            or receipt.get("scope_mode", "data_domain") != mode or bool(receipt.get("native_entries")) != bool(native)):
        raise ValueError("The registered completion does not match the synchronization destination and options.")


def sync_once(
    store,
    domain_id,
    project=None,
    location=None,
    *,
    scope_mode="entry_group",
    native_entries=False,
    owner_name=None,
    session=None,
):
    """Persist the requested revision before I/O, then resume or create its immutable publication."""
    _id(domain_id)
    if scope_mode not in {"entry_group", "data_domain"}:
        raise ValueError("Select entry_group or data_domain for synchronization.")
    native_entries = native_entries or scope_mode == "entry_group"
    with store._transaction(write=True) as conn:
        domain = store._summary(conn, domain_id)
        project, location = domain_home.resolve(domain, project, location)
        domain_home.claim(conn, domain_id, project, location)
        key = (domain_id, project, location, scope_mode, int(native_entries))
        revision = domain["revision"]
        conn.execute(SCHEMA)
        if "completed_confirmation" not in {row[1] for row in conn.execute("PRAGMA table_info(google_sync_checkpoints)")}:
            conn.execute("ALTER TABLE google_sync_checkpoints ADD COLUMN completed_confirmation TEXT")
        conn.execute(TRIGGER)
        conn.execute(
            """INSERT OR IGNORE INTO google_sync_checkpoints
            (domain_id,project,location,scope_mode,native_entries,requested_revision,state)
            VALUES(?,?,?,?,?,?,'pending')""",
            (*key, revision),
        )
        checkpoint = current_state(conn, key)

    options = dict(scope_mode=scope_mode, native_entries=native_entries, owner_name=owner_name)
    try:
        completed = checkpoint["completed_revision"] == revision
        confirmation = checkpoint["completed_confirmation"] if completed else None
        if confirmation is None:
            preview = import_google(store, domain_id, project, location, expected_revision=revision, **options)
            confirmation = preview["confirmation"]
            if not completed:
                receipt = import_google(
                    store, domain_id, project, location, session=session, expected_revision=revision,
                    confirmation=confirmation, **options,
                )
                if receipt["revision"] != revision or receipt["resource"] != preview["resource"]:
                    raise ValueError("The synchronized receipt differs from the planned domain revision.")
        with store._transaction(write=True) as conn:
            _checkpoint_receipt(conn, store, key, revision, confirmation)
            conn.execute(
                """UPDATE google_sync_checkpoints SET completed_revision=?,completed_confirmation=?,
                state=CASE WHEN requested_revision=? THEN 'synchronized' ELSE 'pending' END,last_error=NULL
                WHERE """ + WHERE + " AND (completed_revision IS NULL OR completed_revision<=?)",
                (revision, confirmation, revision, *key, revision),
            )
            return current_state(conn, key)
    except Exception as exc:
        with store._transaction(write=True) as conn:
            conn.execute(
                "UPDATE google_sync_checkpoints SET state='retry',last_error=? WHERE "
                + WHERE
                + " AND requested_revision=? AND completed_revision IS ? AND completed_confirmation IS ?",
                (str(exc)[:2048], *key, revision, checkpoint["completed_revision"], checkpoint["completed_confirmation"]),
            )
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--home", default=os.environ.get("KC_HOME"), help="Workspace containing domains.sqlite3"
    )
    parser.add_argument("--domain", required=True)
    parser.add_argument("--project", help="Check the domain's home project or select one for a legacy domain")
    parser.add_argument("--location", help="Check the domain's home Google Cloud location")
    parser.add_argument("--scope-mode", choices=("data_domain", "entry_group"), default="entry_group")
    parser.add_argument("--owner-name", help="Owner for initial DataDomain creation")
    parser.add_argument(
        "--native-entries", action="store_true", help="Also index individual records for a DataDomain"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--watch", action="store_true", help="Continue polling; retry failures after the interval"
    )
    mode.add_argument(
        "--once", action="store_true", help="Catch up to the latest saved revision and exit (default)"
    )
    parser.add_argument("--interval", type=int, default=60, help="Seconds between checks, default 60")
    args = parser.parse_args(argv)
    if not args.home or args.interval < 1:
        parser.error("Specify --home (or KC_HOME) and a positive interval.")
    path = domain_path(args.home)
    if not path.is_file():
        parser.error("The selected workspace contains no domains.sqlite3.")
    store = DomainStore(path)
    last = None
    while True:
        try:
            state = sync_once(
                store,
                args.domain,
                args.project,
                args.location,
                scope_mode=args.scope_mode,
                native_entries=args.native_entries,
                owner_name=args.owner_name,
            )
            if state != last:
                print(json.dumps(state), flush=True)
            last = state
        except Exception as exc:
            print(str(exc), file=sys.stderr, flush=True)
            if not args.watch:
                return 1
        if not args.watch:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
