"""Resolve the domain before listing the assets of one immutable Google publication."""

import re

from reader import _directory, _page, _paging, _publication_args, _resolve, _tool


async def snapshot_read(call, reference, project, revision, operation, expected_publication=None, **options):
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive integer snapshot revision.")
    directory = await _directory(call, project, reference, revision=revision, expected_publication=expected_publication)
    matches = _resolve(reference, directory.domains)
    if len(matches) != 1:
        return directory.unresolved(matches)
    domain = matches[0]
    if selection := directory.selection_result(domain):
        return selection
    if directory.publications is None:
        return {"state": "google_connection_required", "domain": domain,
                "message": "Open this domain with the Reader's gcloud backend."}
    selected = domain["revision"] if revision is None else revision
    scoped_read = directory.reader(call, domain, selected)
    page = await scoped_read(operation, {"domain_id": domain["id"], **options})
    if ((page["domain_id"], page["project"], page["location"], page["revision"]) !=
            (domain["id"], domain["project"], domain["location"], selected)):
        raise ValueError("The result belongs to a different Google publication.")
    return {**page, "domain": domain, "backend": "gcloud"}


async def catalog_assets(call, reference, project=None, revision=None, limit=25, offset=0, expected_publication=None,
                         expected_inventory=None):
    _paging(limit, offset)
    if expected_inventory is not None and (not isinstance(expected_inventory, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_inventory)):
        raise ValueError("Use the inventory fingerprint returned by the previous table page.")
    page = await snapshot_read(call, reference, project, revision, "list_google_assets", expected_publication, limit=limit, offset=offset)
    if "state" in page:
        return page
    if page["origin"] != "google_bigquery_metadata":
        raise ValueError("Google returned an unexpected inventory origin.")
    domain = page["domain"]
    scope = {"reference": domain["reference"], "project": domain["project"], "revision": page["revision"],
             **_publication_args(domain, page["revision"])}
    inventory = page.get("inventory_fingerprint")
    if not isinstance(inventory, str) or not re.fullmatch(r"[a-f0-9]{64}", inventory):
        raise ValueError("The table inventory is missing its fingerprint.")
    total = page["total"]
    if (type(total) is not int or total < 0 or len(page["assets"]) != min(limit, max(0, total - offset))
            or any(page[key] != value for key, value in _page(total, limit, offset).items())):
        raise ValueError("Google returned an inconsistent asset inventory page.")
    if expected_inventory is not None and expected_inventory != inventory:
        restart = _tool("list_catalog_assets", {**scope, "limit": limit, "offset": 0}, server="knowledge-catalog-reader")
        metadata = {k: v for k, v in page.items() if k not in ("assets", "next_offset")}
        return {**metadata, "state": "asset_inventory_changed", "expected_inventory": expected_inventory,
                "restart_page": restart}
    continuation = None if page["next_offset"] is None else _tool(
        "list_catalog_assets", {**scope, "limit": limit, "offset": page["next_offset"], "expected_inventory": inventory},
        server="knowledge-catalog-reader")
    return {**page, "state": "catalog_assets", "next_page": continuation}
