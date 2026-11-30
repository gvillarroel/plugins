"""Synchronize saved edits from one explicitly selected editorial domain to Google."""

import argparse
import json
import os
import sys
import time

from . import domain_home
from .domain_google_import import import_google
from .domains import DomainStore, _id, domain_path

SCHEMA = """CREATE TABLE IF NOT EXISTS google_sync_checkpoints (
    domain_id TEXT NOT NULL REFERENCES domains(id), project TEXT NOT NULL, location TEXT NOT NULL,
    scope_mode TEXT NOT NULL, native_entries INTEGER NOT NULL, requested_revision INTEGER NOT NULL,
    completed_revision INTEGER, state TEXT NOT NULL, last_error TEXT,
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
        conn.execute(TRIGGER)
        conn.execute(
            """INSERT OR IGNORE INTO google_sync_checkpoints
            (domain_id,project,location,scope_mode,native_entries,requested_revision,state)
            VALUES(?,?,?,?,?,?,'pending')""",
            (*key, revision),
        )
        checkpoint = current_state(conn, key)
        if checkpoint["completed_revision"] == revision and checkpoint["state"] == "synchronized":
            return checkpoint

    options = dict(scope_mode=scope_mode, native_entries=native_entries, owner_name=owner_name)
    try:
        preview = import_google(store, domain_id, project, location, **options)
        revision = preview["revision"]
        # Manual sync may already have verified this exact destination before this worker was enabled.
        with store._transaction() as conn:
            candidates = conn.execute(
                """SELECT value FROM google_import_receipts
                WHERE domain_id=? AND binding=? AND step LIKE 'complete/%'""",
                (domain_id, preview["target"]),
            )
            existing = any(
                r.get("revision") == revision
                and r.get("resource") == preview["resource"]
                and r.get("editorial_content_version") == "v1"
                and (not native_entries or r.get("native_entries"))
                for r in (json.loads(row[0]) for row in candidates)
            )
        if not existing:
            receipt = import_google(
                store,
                domain_id,
                project,
                location,
                session=session,
                confirmation=preview["confirmation"],
                **options,
            )
            if receipt["revision"] != revision or receipt["resource"] != preview["resource"]:
                raise ValueError("The synchronized receipt differs from the planned domain revision.")
    except Exception as exc:
        with store._transaction(write=True) as conn:
            conn.execute(
                "UPDATE google_sync_checkpoints SET state='retry',last_error=? WHERE "
                + WHERE
                + " AND requested_revision=? AND (completed_revision IS NULL OR completed_revision<?)",
                (str(exc)[:2048], *key, revision, revision),
            )
        raise
    with store._transaction(write=True) as conn:
        conn.execute(
            """UPDATE google_sync_checkpoints SET completed_revision=?,
            state=CASE WHEN requested_revision=? THEN 'synchronized' ELSE 'pending' END,last_error=NULL
            WHERE """
            + WHERE
            + " AND (completed_revision IS NULL OR completed_revision<=?)",
            (revision, revision, *key, revision),
        )
        return current_state(conn, key)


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
