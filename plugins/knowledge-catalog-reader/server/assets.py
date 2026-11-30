"""Resolve the domain before listing the assets of one immutable Google publication."""

from reader import _directory, _page, _paging, _resolve, _tool


async def catalog_assets(call, reference, project=None, revision=None, limit=25, offset=0):
    _paging(limit, offset)
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive integer snapshot revision.")
    directory = await _directory(call, project, reference)
    matches = _resolve(reference, directory.domains)
    if len(matches) != 1:
        return directory.unresolved(matches)
    domain = matches[0]
    if native := directory.native_result(domain):
        return native
    if directory.publications is None:
        return {"state": "google_connection_required", "domain": domain,
                "message": "Open this inventory with the Reader's gcloud backend."}
    selected = domain["revision"] if revision is None else revision
    scope = {"reference": domain["reference"], "project": domain["project"], "revision": selected}
    scoped_read = directory.reader(call, domain, selected)
    page = await scoped_read("list_google_assets", {"domain_id": domain["id"], "limit": limit, "offset": offset})
    if ((page["domain_id"], page["project"], page["location"], page["revision"]) !=
            (domain["id"], domain["project"], domain["location"], selected)
            or page["origin"] != "google_bigquery_metadata"):
        raise ValueError("The asset inventory belongs to a different Google publication.")
    total = page["total"]
    if (type(total) is not int or total < 0 or len(page["assets"]) != min(limit, max(0, total - offset))
            or any(page[key] != value for key, value in _page(total, limit, offset).items())):
        raise ValueError("Google returned an inconsistent asset inventory page.")
    continuation = None if page["next_offset"] is None else _tool(
        "list_catalog_assets", {**scope, "limit": limit, "offset": page["next_offset"]}, server="knowledge-catalog-reader")
    return {**page, "domain": domain, "state": "catalog_assets", "backend": "gcloud", "next_page": continuation}
