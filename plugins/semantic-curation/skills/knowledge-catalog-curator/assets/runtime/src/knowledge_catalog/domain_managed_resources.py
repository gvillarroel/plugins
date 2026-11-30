"""Read an explicitly referenced Google glossary or data product through Dataplex REST."""

import re
from contextlib import nullcontext

from . import domain_provider
from .domain_google_import import google_request
from .domains import _id, _revision
from .gcp import CatalogClient, CatalogError

ID = r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,255}"
ROOT = re.compile(rf"projects/({domain_provider._PROJECT})/locations/({domain_provider._LOCATION})/"
                  rf"(glossaries|dataProducts)/({ID})")
VIEWS = {"glossaries": {"glossary": None, "terms": "terms", "categories": "categories"},
         "dataProducts": {"product": None, "assets": "dataAssets"}}
COUNTS = {"glossaries": ("termCount", "categoryCount"), "dataProducts": ("assetCount",)}
CARD_FIELDS = ("name", "uid", "displayName", "description", "updateTime")
ASSET_FIELDS = ("name", "uid", "updateTime", "resource")


def _linked_resource(store, domain_id, expected_revision, source_id, collection):
    with store._transaction() as conn:
        domain = store._summary(conn, domain_id)
        _revision(domain, expected_revision)
        source = conn.execute("SELECT origin,reference FROM items WHERE domain_id=? AND kind='source' AND id=?",
                              (domain_id, _id(source_id))).fetchone()
    if source is None:
        raise ValueError("Select a source registered in this domain and revision.")
    reference = source["reference"]
    for prefix in ("https://dataplex.googleapis.com/v1/", "//dataplex.googleapis.com/"):
        if reference.startswith(prefix):
            reference = reference[len(prefix):]
            break
    indexed = None
    if source["origin"] == "google":
        # Indexed sources must still be members of the bound native domain.
        domain, refs, _ = store._bound(domain_id, [source_id])
        _revision(domain, expected_revision)
        indexed, = refs
        entry = domain_provider._entry_parts(indexed)
        if entry[3] == "@dataplex":
            reference = entry[4].removeprefix("dataplex.googleapis.com/")
    match = ROOT.fullmatch(reference)
    if match is None or match[3] != collection:
        raise ValueError(f"Choose a source whose reference names a Google {collection} resource directly.")
    if indexed and domain_provider._entry_parts(indexed)[2] != match[2]:
        raise ValueError("The indexed source and its managed resource belong to different locations.")
    return domain, source["reference"], indexed, match


def _project_names(client, projects):
    if len(projects) > 1:
        if len(projects) > 2 or len({p.isdigit() for p in projects}) != 2:
            raise CatalogError("Google returned a managed resource from a different project.")
        info = google_request(client.session, {"method": "GET",
            "url": "https://cloudresourcemanager.googleapis.com/v1/projects/" + client.project})
        if not projects.issubset({info.get("projectId"), info.get("projectNumber")}):
            raise CatalogError("Google returned a managed resource from a different project.")


def _parent_names(client, requested, actual, indexed):
    original = ROOT.fullmatch(requested)
    named = ROOT.fullmatch(actual) if isinstance(actual, str) else None
    if named is None or original.groups()[1:] != named.groups()[1:]:
        raise CatalogError("Google returned a different managed catalog resource.")
    projects = {original[1], named[1]}
    if indexed:
        projects.add(domain_provider._entry_parts(indexed)[1])
    _project_names(client, projects)
    return {"projects/" + p + "/" + requested.split("/", 2)[2] for p in projects}


def _card(row, fields):
    return {k: row[k] for k in fields if isinstance(row.get(k), str)}


def _require_parent(client, parents, candidate):
    """Some API responses use project numbers where the source used a project ID."""
    if not isinstance(candidate, str):
        raise CatalogError("Google returned an invalid managed resource name.")
    if candidate not in parents:
        if len(parents) > 1:
            raise CatalogError("Google returned a child outside the explicitly linked resource.")
        parents.update(_parent_names(client, next(iter(parents)), candidate, None))


def _child(row, client, parents, collection, item_id):
    name = row.get("name") if isinstance(row, dict) else None
    if not isinstance(name, str) or not isinstance(row.get("uid"), str) or not row["uid"]:
        raise CatalogError("Google returned an unidentified managed child resource.")
    parent, separator, child_id = name.rpartition("/" + collection + "/")
    if not separator or not re.fullmatch(ID, child_id) or (item_id and child_id != item_id):
        raise CatalogError("Google returned a child outside the explicitly linked resource.")
    _require_parent(client, parents, parent)
    result = {**_card(row, ASSET_FIELDS if collection == "dataAssets" else CARD_FIELDS), "id": child_id}
    if collection == "dataAssets":
        target = row.get("resource")
        if not isinstance(target, str) or not target.startswith("//"):
            raise CatalogError("Google returned an asset without a full resource name.")
        result["resource"] = target
    else:
        hierarchy = row.get("parent")
        if not isinstance(hierarchy, str):
            raise CatalogError("The glossary hierarchy refers to a different glossary.")
        root, subcategory, category_id = hierarchy.partition("/categories/")
        if subcategory and not re.fullmatch(ID, category_id):
            raise CatalogError("Google returned an invalid category reference.")
        _require_parent(client, parents, root)
        result["parent"] = hierarchy
    return result


def read_managed(store, domain_id, expected_revision, source_id, collection, view, *, item_id=None, limit=50,
                 page_token="", expected_uid=None, session=None):
    if view not in VIEWS[collection]:
        raise ValueError("Choose a supported view for this managed resource.")
    children = VIEWS[collection][view]
    CatalogClient._page_size(limit, maximum=100)
    if not isinstance(page_token, str) or len(page_token) > 4096 or (page_token and not expected_uid):
        raise ValueError("Continue a page with its token and the UID of its managed parent.")
    if item_id is not None and (not isinstance(item_id, str) or not re.fullmatch(ID, item_id) or page_token):
        raise ValueError("Choose an exact child ID and omit the listing token.")
    if not children and (item_id is not None or page_token):
        raise ValueError("Choose a child collection for item lookups or pagination.")
    domain, source_reference, indexed, match = _linked_resource(store, domain_id, expected_revision, source_id, collection)
    project, location, _, _ = match.groups()
    reference = match[0]
    with (domain_provider.google_session(project) if session is None else nullcontext(session)) as authorized:
        if indexed is not None:
            domain_provider._members(domain["binding"], [indexed], authorized)
        client = CatalogClient(project, location, session=authorized)
        fields = ",".join((*CARD_FIELDS, *COUNTS[collection]))
        parent = client._request("GET", reference, params={"fields": fields}, missing_ok=True)
        if parent is None:
            raise CatalogError(f"The linked Google resource was not found (HTTP 404): {reference}")
        parents = _parent_names(client, reference, parent.get("name"), indexed)
        uid = parent.get("uid")
        if not isinstance(uid, str) or not uid or (expected_uid is not None and uid != expected_uid):
            raise CatalogError("The managed resource UID does not match. Reopen the source.")
        parent_card = _card(parent, CARD_FIELDS)
        parent_card.update((k, parent[k]) for k in COUNTS[collection] if type(parent.get(k)) is int)
        result = {"domain_id": domain_id, "revision": expected_revision, "source_id": source_id,
                  "source_reference": source_reference, "source_assignment": "native_domain_entry" if indexed else "editorial_source",
                  "origin": "google_dataplex_rest", "resource_kind": "google_managed_glossary" if collection == "glossaries" else "google_data_product",
                  "approval_semantics": "live_google_metadata", "resource": parent_card, "view": view}
        if children:
            path = reference + "/" + children
            fields = ",".join(ASSET_FIELDS if children == "dataAssets" else (*CARD_FIELDS, "parent"))
            token = None
            if item_id is not None:
                rows = [client._request("GET", path + "/" + item_id, params={"fields": fields})]
            else:
                projection = f"{children}({fields}),nextPageToken"
                if collection == "glossaries":
                    projection += ",unreachableLocations"
                page = client._request("GET", path, params={"fields": projection, "pageSize": limit, "pageToken": page_token})
                rows, token = page.get(children, []), page.get("nextPageToken", "")
                if (not isinstance(rows, list) or len(rows) > limit or not isinstance(token, str)
                        or (token and token == page_token) or page.get("unreachableLocations", []) != []):
                    raise CatalogError("Google returned an incomplete or invalid collection page.")
            items = [_child(row, client, parents, children, item_id) for row in rows]
            if len({row["id"] for row in items}) != len(items):
                raise CatalogError("Google returned duplicate child IDs in one page.")
            latest = client._request("GET", reference, params={"fields": "name,uid"})
            _require_parent(client, parents, latest.get("name"))
            if latest.get("uid") != uid:
                raise CatalogError("The managed resource changed identity while reading its children.")
            result.update(items=items, next_page_token=token or None)
            if token:
                result["next_page"] = {
                    "tool": "read_google_glossary" if collection == "glossaries" else "read_google_data_product",
                    "arguments": {"domain_id": domain_id, "source_id": source_id, "expected_revision": expected_revision,
                                  "expected_uid": uid, "view": view, "limit": limit, "page_token": token},
                }
    with store._transaction() as conn:
        _revision(store._summary(conn, domain_id), expected_revision)
    return result
