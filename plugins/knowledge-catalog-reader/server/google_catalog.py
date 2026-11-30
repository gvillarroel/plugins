"""Adapt domain-scoped Reader calls to Dataplex and BigQuery REST."""

import os

from google_content import read_content, read_document
from google_assets import list_assets
from counts import read_counts
from google_directory import discover
from reader_projects import google_page
from google_witness import read_witness
from snapshot_ref import parse_reference, resolve_publication


def _revision_issues(diagnostics, home):
    """Only listing failures that can hide publications in this specific home."""
    issues = []
    for issue in diagnostics:
        if issue["operation"] in ("projects.search", "projects.get"):
            continue
        if issue.get("project") not in (home["project"], home.get("project_number")):
            continue
        if issue.get("domain_id") not in (None, home["id"]):
            continue
        location = issue.get("location")
        if location and location.rsplit("/", 1)[-1].lower() != home["location"]:
            continue
        issues.append(issue)
    return issues


class GoogleCatalog:
    def __init__(self, api):
        self.api = api

    async def __call__(self, name, args):
        if name == "list_catalog_projects":
            return await google_page(self.api, args.get("page_token", ""))
        if name == "list_domains":
            if "_reader_publication" in args:
                ref = parse_reference(args["_reader_publication"])
                if ref is None or (ref.project, ref.location) != (args.get("project"), args.get("_reader_location")):
                    raise ValueError("The publication reference conflicts with the requested Google home.")
                result = {"snapshots": [await resolve_publication(self.api, ref)]}
            else:
                selection = {"native_id": args["_reader_native"]} if "_reader_native" in args else {}
                result = await discover(self.api, project=args.get("project"), location=args.get("_reader_location"), **selection)
            homes = {}
            for snapshot in result["snapshots"]:
                key = snapshot["project"], snapshot["location"], snapshot["id"]
                revisions = homes.setdefault(key, {})
                revision = snapshot["revision"]
                group = revisions.setdefault(revision, [])
                if snapshot not in group:
                    if any(s.get("dataset") == snapshot.get("dataset") for s in group):
                        raise ValueError("Google returned conflicting identities for one physical publication.")
                    group.append(snapshot)
            domains = []
            for revisions in homes.values():
                latest = revisions[max(revisions)][0]
                domain = {k: latest[k] for k in ("id", "title", "project", "location", "revision", "project_number")
                          if k in latest}
                issues = _revision_issues(result.get("diagnostics", ()), latest)
                domain["available_revisions"] = sorted(revisions, reverse=True)
                if "_reader_publication" in args:
                    domain["revision_discovery"] = "pinned"
                elif issues:
                    domain.update(revision_discovery="partial", revision_diagnostics=issues)
                else:
                    domain["revision_discovery"] = "complete"
                domains.append(domain)
            native = {}
            for domain in result.get("native_domains", []):
                key = domain["project"], domain["location"], domain["id"]
                if key in native:
                    raise ValueError("Google returned conflicting identities for one native data domain.")
                native[key] = domain
                domains.append(domain)
            return {"domains": domains, "_google_publications": homes, "_native_domains": native,
                    "backend": "gcloud", **{k: result[k] for k in ("complete", "diagnostics", "native_coverage") if k in result}}
        if name in ("review_domain_content", "open_domain"):
            raise ValueError("This connection reads Google publications. Use origin='google' or connect an editorial workspace.")
        snapshot = args.get("_google_snapshot")
        if not snapshot or snapshot["id"] != args.get("domain_id") or snapshot["revision"] != args.get("expected_revision"):
            raise ValueError("A direct Google read requires one resolved domain and snapshot revision.")
        if name == "read_google_domain_content":
            page = await read_content(self.api, snapshot, **{k: args[k] for k in
                                      ("status", "kind", "offset", "limit", "content_key", "include_values") if k in args})
            return {**page, "query_project": os.environ.get("KC_READER_QUERY_PROJECT") or snapshot["project"]}
        if name == "read_domain_document":
            return await read_document(self.api, snapshot, **{k: args[k] for k in ("source_id", "sha256", "offset", "limit")})
        if name == "read_domain_witness":
            return await read_witness(self.api, snapshot, **{k: args[k] for k in ("source_id", "sha256", "locator", "quote")})
        if name == "list_google_assets":
            return await list_assets(self.api, snapshot, limit=args["limit"], offset=args["offset"])
        if name == "read_google_counts":
            return await read_counts(self.api, snapshot)
        raise ValueError("The direct Google connection supports catalog reads only.")
