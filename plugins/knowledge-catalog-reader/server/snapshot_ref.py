"""Portable references to a single physical editorial publication on Google."""

from dataclasses import dataclass
import re

from bigquery_target import TABLE
from google_completion import completion_fields, merge_completion, verified_completion
from google_directory import DATAPLEX, DOMAIN, LOCATION, PROJECT, _identity, group_id

PREFIX = "kc-snapshot://"
TEMPLATE = PREFIX + "{project}/{location}/{domain_id}/{revision}/{stamp}/{group_uid}/{anchor}"
_FORM = re.compile(re.escape(PREFIX) + "/".join((
    f"({PROJECT.pattern})", f"({LOCATION.pattern})", f"({DOMAIN.pattern})", r"([1-9][0-9]{0,18})",
    r"([0-9a-f]{24})", r"([A-Za-z0-9_-]{1,128})", r"([0-9a-f]{64})")))


@dataclass(frozen=True)
class SnapshotRef:
    project: str
    location: str
    domain_id: str
    revision: int
    stamp: str
    uid: str
    anchor: str


def parse_reference(value):
    if not isinstance(value, str) or not value.strip().startswith(PREFIX):
        return None
    match = _FORM.fullmatch(value.strip())
    if not match or int(match[4]) > 2**63 - 1:
        raise ValueError("Use the complete snapshot_reference returned by the Google Reader.")
    return SnapshotRef(*match.groups()[:3], int(match[4]), match[5], match[6], match[7])


def publication_reference(snapshot, catalog_entry):
    if snapshot.get("scope_mode") != "entry_group" or not catalog_entry:
        return None
    anchor = re.fullmatch(r"projects/([^/]+)/(.+)/entries/record-([0-9a-f]{64})", catalog_entry)
    group = snapshot.get("entry_group", "").split("/", 2)
    if not anchor or len(group) != 3 or anchor[2] != group[2]:
        return None
    project = snapshot["project"]
    number = snapshot.get("project_number")
    if anchor[1] not in (project, number):
        return None
    ref = TEMPLATE.format(project=project, location=snapshot["location"], domain_id=snapshot["id"],
                          revision=snapshot["revision"], stamp=snapshot["snapshot"],
                          group_uid=snapshot["entry_group_uid"], anchor=anchor[3])
    return ref if _FORM.fullmatch(ref) else None


async def resolve_publication(api, ref):
    # Imported here because the editorial content verifier also uses the public Reader validators.
    from google_assets import verified_dataset
    from google_content import ENTRY_TYPE, _canonical, _json, _native_data, _scope, _sha

    group_suffix = f"locations/{ref.location}/entryGroups/{group_id(ref.domain_id, ref.revision)}"
    group = f"projects/{ref.project}/{group_suffix}"
    data = await api.get(f"{DATAPLEX}/{group}", params={"fields": "name,uid,displayName,labels"})
    canonical = re.fullmatch(r"projects/([0-9]{6,30})/" + re.escape(group_suffix), data.get("name") or "")
    number = canonical[1] if canonical else None
    labels = data.get("labels")
    required = {"kc_managed": "semantic-curation", "kc_schema": "editorial-v1", "kc_domain": ref.domain_id,
                "kc_revision": str(ref.revision), "kc_snapshot": ref.stamp}
    if ((data.get("name") != group and not canonical) or data.get("uid") != ref.uid
            or not isinstance(labels, dict) or any(labels.get(k) != v for k, v in required.items())):
        raise ValueError("The Google entry group does not match this publication's identity, revision or fingerprint.")
    name = group + "/entries/record-" + ref.anchor
    entry = await api.get(f"{DATAPLEX}/{name}", params={"view": "FULL"})
    # Google can echo the requested spelling but return a numeric native type. Confirm
    # the number supplied by Dataplex against the same group UID, without projects.get.
    native_type = re.fullmatch(r"projects/([0-9]{6,30})/" + re.escape(f"locations/{ref.location}/entryTypes/{ENTRY_TYPE}"),
                               entry.get("entryType") or "")
    if number is None and native_type:
        number = native_type[1]
        number_group = f"projects/{number}/{group_suffix}"
        alias = await api.get(f"{DATAPLEX}/{number_group}", params={"fields": "name,uid"})
        if alias.get("uid") != ref.uid or alias.get("name") not in (group, number_group):
            raise ValueError("Google did not confirm the project alias for the pinned entry group.")
    snapshot = {**_identity(ref.domain_id, str(ref.revision), ref.stamp), "project": ref.project,
                "project_number": number, "location": ref.location, "entry_group": group, "entry_group_uid": ref.uid,
                "scope_mode": "entry_group",
                "title": (data.get("displayName") or ref.domain_id).removesuffix(f" · revision {ref.revision}")}
    scope = _scope(snapshot)
    # A formal-domain index can have exactly the same name and labels as a physical
    # group publication. Its native editorial aspect names the actual logical owner.
    snapshot, source, aspect = await _native_data(api, snapshot, name, entry=entry)
    table = scope["dataset"] + "/tables/" + TABLE
    key, status = aspect.get("content_key"), aspect.get("approval_status")
    labels = {"kc_domain": ref.domain_id, "kc_revision": str(ref.revision), "approval_status": status}
    if (not isinstance(key, str) or not key or status not in ("pending", "approved")
            or _sha(_json([key, status]).encode()) != ref.anchor
            or aspect.get("domain_resource") != _canonical(snapshot, group) or aspect.get("domain_uid") != ref.uid
            or aspect.get("domain_id") != ref.domain_id or type(aspect.get("revision")) not in (int, float)
            or aspect["revision"] != ref.revision
            or aspect.get("table_resource") != table or source.get("resource") != table
            or source.get("system") != "Knowledge Catalog Curator" or source.get("labels") != labels):
        raise ValueError("The pinned native record does not establish ownership of this physical publication.")
    dataset = await verified_dataset(api, snapshot, scope, return_metadata=True)
    snapshot.update(merge_completion(completion_fields(data["labels"]), completion_fields(dataset.get("labels", {}))))
    if dataset.get("creationTime"):
        snapshot["dataset_created"] = dataset["creationTime"]
    return await verified_completion(api, snapshot)
