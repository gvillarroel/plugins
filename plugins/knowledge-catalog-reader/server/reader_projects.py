"""List project choices without scanning Dataplex or borrowing a hosted operator's identity."""

from google_api import GoogleAPIError
from google_directory import CRM, PROJECT, _choices


def validate_token(token):
    if not isinstance(token, str) or len(token) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in token):
        raise ValueError("Use a valid project continuation token.")


def configured_page(note, *, hosted=False):
    # Hosted connections publish only their explicit deployment configuration.
    # Desktop-specific settings may refer to a different user's gcloud profile.
    ids = _choices(None, "PROJECTS", PROJECT, desktop_settings=not hosted)
    return {"source": "configured" if ids or hosted else "unavailable", "discovery_note": note,
            "projects": [{"project_id": pid, "display_name": pid} for pid in ids], "next_page_token": ""}


def public_page(data, requested_token):
    projects = {}
    rows = data.get("projects")
    token = data.get("next_page_token", "")
    validate_token(token)
    if (token and token == requested_token) or not isinstance(rows, list):
        raise ValueError("The catalog returned an invalid project page.")
    for row in rows:
        pid = row.get("project_id") if isinstance(row, dict) else None
        if not isinstance(pid, str) or not PROJECT.fullmatch(pid):
            raise ValueError("The catalog returned an invalid project identifier.")
        label = row.get("display_name")
        projects[pid] = label[:200] if isinstance(label, str) and label.strip() else pid
    return {"projects": [{"project_id": pid, "display_name": label} for pid, label in sorted(projects.items())],
            "source": data["source"], "discovery_note": data.get("discovery_note"), "next_page_token": token}


async def google_page(api, page_token):
    params = {"query": "state:ACTIVE", "pageSize": 100, "fields": "projects(projectId,displayName,state),nextPageToken"}
    if page_token:
        params["pageToken"] = page_token
    try:
        data = await api.get(CRM + ":search", params=params)
    except GoogleAPIError as exc:
        if exc.service == "gcloud" or exc.status == 401:
            note = ("Check the Google Cloud CLI installation and run gcloud auth login on this computer. "
                    "You can also enter a project ID.")
        elif exc.status == 403:
            note = ("Google denied project discovery. Check the active gcloud account and its Resource Manager "
                    "access, or enter a project ID.")
        else:
            note = "Google project discovery is unavailable. Retry or enter a project ID."
        if page_token:
            raise ValueError(note) from None
        return configured_page(note)
    rows = data.get("projects", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Resource Manager returned an invalid project list.")
    return public_page({"source": "google", "next_page_token": data.get("nextPageToken", ""),
                        "projects": [{"project_id": row.get("projectId"), "display_name": row.get("displayName")}
                                     for row in rows if row.get("state") == "ACTIVE"]}, page_token)
