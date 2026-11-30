"""Offer configured hosting projects and optionally discover the local operator's GCP projects."""

import re

from requests.exceptions import RequestException

from . import domain_provider as google
from .gcp import CatalogError
from .workflow import Workflow


def catalog_projects(home, *, discover=False, page_token="", local_discovery=True):
    config = Workflow.read_config(home)
    allowed = config["allowed_projects"]
    default = config["project"]
    configured = set(allowed) | ({default} if default else set())
    names = {pid: pid for pid in configured}
    next_token = ""
    note = None
    if not isinstance(page_token, str) or len(page_token) > 4096 or (page_token and not discover):
        raise ValueError("Use a project discovery page token with discover=true.")
    if discover and not local_discovery:
        note = "This hosted connector lists projects configured by its administrator."
    elif discover:
        params = {"query": "state:ACTIVE", "pageSize": 100,
                  "fields": "projects(projectId,displayName,state),nextPageToken"}
        if page_token:
            params["pageToken"] = page_token
        try:
            with google._authorized_session(default or None) as session:
                response = session.get("https://cloudresourcemanager.googleapis.com/v3/projects:search",
                                       params=params, timeout=15, allow_redirects=False)
                if response.status_code != 200:
                    raise CatalogError("Google project discovery failed.")
                data = response.json()
            rows = data.get("projects", []) if isinstance(data, dict) else None
            if not isinstance(rows, list) or not isinstance(data.get("nextPageToken", ""), str):
                raise CatalogError("Google returned an invalid project list.")
            for row in rows:
                if not isinstance(row, dict):
                    raise CatalogError("Google returned an invalid project.")
                pid, label = row.get("projectId"), row.get("displayName")
                if row.get("state") == "ACTIVE" and isinstance(pid, str) and re.fullmatch(google._PROJECT, pid):
                    names[pid] = label if isinstance(label, str) and label else pid
            next_token = data.get("nextPageToken", "")
            if next_token and (next_token == page_token or len(next_token) > 4096):
                raise CatalogError("Google returned an invalid continuation token.")
        except (CatalogError, RequestException, ValueError) as exc:
            if page_token:
                raise CatalogError("Could not load this page of Google Cloud projects.") from exc
            names = {pid: pid for pid in configured}
            next_token = ""
            note = "Google project discovery is unavailable. Choose a configured project or enter its ID."
    return {
        "projects": [
            {"project_id": pid, "display_name": names[pid],
             "locations": Workflow.domain_locations(config, pid),
             "write_enabled": bool(config["writes_enabled"] and pid in allowed)}
            for pid in sorted(names)
        ],
        "default_project": default, "default_location": config["location"],
        "next_page_token": next_token, "discovery_note": note,
    }
