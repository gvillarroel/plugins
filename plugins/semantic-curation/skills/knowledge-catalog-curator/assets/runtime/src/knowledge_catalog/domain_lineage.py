"""Show live BigQuery lineage only when both endpoints belong to the selected domain."""

import re
import secrets
from collections import OrderedDict
from contextlib import nullcontext
from functools import lru_cache
from threading import Lock

from . import domain_home, domain_provider
from .domain_google_export import BQ
from .domain_google_import import google_request
from .domain_google_query import _published_receipt
from .domain_google_restore import _restore_google
from .domain_scans import TABLE, bound_table
from .domains import _revision
from .gcp import CatalogError
from .lineage_gcp import LineageClient, _segment

# Google's continuation is private and may describe assets outside the domain.
# Keep it server-side. An evicted cursor or a restarted server can restart the search.
_cursors = OrderedDict()
_cursor_lock = Lock()


def _google_token(handle, scope):
    if not handle:
        return ""
    with _cursor_lock:
        saved = _cursors.get(handle)
    if not saved or saved[0] != scope:
        raise ValueError("The lineage page token expired or belongs to another selection. Restart from the first page.")
    return saved[1]


def _next_cursor(token, scope):
    if not token:
        return None
    handle = secrets.token_urlsafe(24)
    with _cursor_lock:
        _cursors[handle] = scope, token
        if len(_cursors) > 1024:
            _cursors.popitem(last=False)
    return handle


def _fqn(resource):
    _, _, project, _, dataset, _, table = resource.split("/")
    # Escape reserved segment characters only. Plain Unicode BigQuery table names keep their native FQN.
    return "bigquery:" + ".".join(_segment(part) if re.search(r"[.:`\s]", part) else part
                                 for part in (project, dataset, table))


def _synchronized(store, domain, revision, reference, session):
    live = {row["reference"] for row in domain_provider.discover(domain["binding"], session=session)}
    if domain_provider.domain_context(domain["binding"], session=session)["uid"] != domain["google_uid"]:
        raise ValueError("The Google domain identity changed during the lineage query.")
    with store._transaction() as conn:
        _revision(store._summary(conn, domain["id"]), revision)
        rows = conn.execute("SELECT reference FROM items WHERE domain_id=? AND kind='source' AND origin='google'",
                            (domain["id"],))
        saved = {row[0] for row in rows}
    members = live & saved
    if reference not in members:
        raise ValueError("Google no longer includes the selected source in this domain.")
    names = set()
    for member in members:
        parts = domain_provider._entry_parts(member)
        if parts[3] == "@bigquery" and TABLE.fullmatch(parts[4]):
            names.add(_fqn(parts[4]))
    return names


def _snapshot_peers(receipt, resource, session):
    _, _, project, _, dataset, _, anchor = resource.split("/")
    tables = receipt["tables"].keys() & receipt["counts"].keys() & receipt["row_sha256"].keys()
    names = {_fqn(resource.rsplit("/", 1)[0] + "/" + table): table for table in tables
             if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table)}

    @lru_cache(maxsize=100)
    def contains(fqn):
        table = names.get(fqn)
        if table is None:
            return False
        if table == anchor:
            return True  # _restore_google has just verified this table.
        url = f"{BQ}/projects/{project}/datasets/{dataset}/tables/{table}"
        header = google_request(session, {"method": "GET", "url": url}, missing=True)
        return bool(header and header.get("type") == "TABLE"
                    and header.get("tableReference") == {"projectId": project, "datasetId": dataset, "tableId": table}
                    and header.get("numRows") == str(receipt["counts"][table]))

    return contains


def _verified_links(links, anchor, direction, contains_peer):
    selected = []
    for link in links:
        source, target = link.get("source"), link.get("target")
        if not isinstance(source, dict) or not isinstance(target, dict):
            continue
        source, target = source.get("fullyQualifiedName"), target.get("fullyQualifiedName")
        primary, peer = (target, source) if direction == "upstream" else (source, target)
        if primary == anchor and isinstance(peer, str) and contains_peer(peer):
            selected.append({"source": source, "target": target})
    return selected


def read_google_lineage(store, domain_id, expected_revision, *, source_id=None, direction="upstream", limit=50,
                        page_token="", session=None):
    if type(expected_revision) is not int or expected_revision < 1:
        raise ValueError("Choose a positive domain revision.")
    LineageClient._page(page_token, limit)
    if len(page_token) > 64 or direction not in ("upstream", "downstream"):
        raise ValueError("Choose a valid lineage direction and continuation token.")
    if source_id is None:
        receipt, _ = _published_receipt(store, domain_id, expected_revision, None)
        project, location = domain_home.receipt_home(receipt)
        identity = receipt["confirmation"]
    else:
        domain, reference, resource, project, location = bound_table(store, domain_id, expected_revision, source_id)
        identity = domain["google_uid"]

    with (domain_provider.google_session(project) if session is None else nullcontext(session)) as authorized:
        if source_id is None:
            verified = _restore_google(store, receipt, session=authorized, editorial_table_only=True)
            resource = verified["resource"].removeprefix("//")
            contains_peer = _snapshot_peers(receipt, resource, authorized)
        else:
            domain_provider._members(domain["binding"], [reference], authorized)
        anchor = _fqn(resource)
        scope = (str(store.path), domain_id, expected_revision, identity, source_id, project, location, anchor,
                 direction, limit)
        token = _google_token(page_token, scope)
        page = LineageClient(project, location, authorized).search_links(anchor, direction, token, limit)
        links = page.get("links", [])
        continuation = page.get("nextPageToken", "")
        if len(links) > limit or len(continuation) > 8192 or (continuation and continuation == token):
            raise CatalogError("Google returned an inconsistent lineage page.")
        if source_id is not None:
            members = _synchronized(store, domain, expected_revision, reference, authorized)
            contains_peer = members.__contains__
        selected = _verified_links(links, anchor, direction, contains_peer)
        if selected and source_id is None:
            _restore_google(store, receipt, session=authorized, editorial_table_only=True)
    return {"domain_id": domain_id, "revision": expected_revision, "source_id": source_id,
            "target_kind": "editorial_snapshot_table" if source_id is None else "synchronized_source",
            "source_fqn": anchor, "direction": direction, "lineage_project": project, "lineage_location": location,
            "origin": "google_data_lineage_rest", "observation": "live", "links": selected,
            "omitted_links": len(links) - len(selected), "next_page_token": _next_cursor(continuation, scope)}
