"""Discover immutable editorial snapshots in the caller's Google catalog and BigQuery projects."""

import asyncio
import hashlib
import os
import re

from google_api import GoogleAPIError, SERVICES
from google_completion import CompletionError, completion_fields, merge_completion, verified_completion


CRM = "https://cloudresourcemanager.googleapis.com/v3/projects"
DATAPLEX = "https://dataplex.googleapis.com/v1"
BIGQUERY = "https://bigquery.googleapis.com/bigquery/v2"
PROJECT = re.compile(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})")
LOCATION = re.compile(r"[a-z][a-z0-9-]{0,62}")
DOMAIN = re.compile(r"[a-z][a-z0-9-]{0,62}")
STAMP = re.compile(r"[0-9a-f]{24}")


def _choices(explicit, setting, pattern, *, desktop_settings=True):
    variable = f"KC_READER_{setting}"
    if explicit is not None:
        choices = [explicit]
    else:
        desktop_variable = f"KC_READER_DESKTOP_{setting}"
        if desktop_settings and os.environ.get(desktop_variable, "").strip():
            variable = desktop_variable
        value = os.environ.get(variable, "").strip()
        choices = [v.strip() for v in value.split(",")] if value else []
    if any(not isinstance(v, str) or not pattern.fullmatch(v) for v in choices):
        raise ValueError(f"Invalid identifier in the discovery scope for {variable}.")
    return sorted(set(choices))


def _optional_failure(exc):
    return (exc.status in (403, 404, 408, 429) or isinstance(exc.status, int) and 500 <= exc.status < 600
            or exc.service in SERVICES and exc.status is None and exc.reason in ("CONNECTION_FAILED", "REQUEST_TIMEOUT"))


def _project_identity(row, requested=None):
    project = row.get("projectId")
    name = row.get("name")
    number = re.fullmatch(r"projects/([0-9]+)", name) if isinstance(name, str) else None
    if (not isinstance(project, str) or not PROJECT.fullmatch(project) or not number
            or requested is not None and requested not in (project, number[1])):
        raise ValueError("Resource Manager returned a different or invalid project identity.")
    return project, number[1]


def _resource(name, project, number, location, collection):
    parts = name.split("/") if isinstance(name, str) else []
    if (len(parts) != 6 or parts[0] != "projects" or parts[1] not in (project, number)
            or parts[2] != "locations" or not LOCATION.fullmatch(parts[3]) or location not in (None, parts[3])
            or parts[4] != collection or not re.fullmatch(r"[a-z][a-z0-9-]*", parts[5])):
        raise ValueError("Dataplex returned a resource outside the requested catalog scope.")
    return parts[3], parts[5]


def _identity(domain, revision, stamp):
    if (not isinstance(domain, str) or not DOMAIN.fullmatch(domain)
            or not isinstance(revision, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", revision)
            or not isinstance(stamp, str) or not STAMP.fullmatch(stamp)):
        raise ValueError("The managed snapshot has invalid identity labels.")
    return {"id": domain, "revision": int(revision), "snapshot": stamp,
            "dataset": f"kc_{domain.replace('-', '_')}_r{revision}_{stamp[:12]}"}


def _uid(row):
    value = row.get("uid")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Dataplex omitted a catalog resource UID.")
    return value


def group_id(domain, revision):
    suffix = hashlib.sha256(f"{domain}/{revision}".encode()).hexdigest()[:20]
    return f"kc-{domain[:24].rstrip('-')}-r{revision}-{suffix}"


def _assignment(row, binding, project, number):
    name = row.get("name")
    prefixes = [binding + "/bindings/"]
    if number:
        prefixes.append(prefixes[0].replace(f"projects/{project}/", f"projects/{number}/", 1))
    binding_id = next((name[len(prefix):] for prefix in prefixes if isinstance(name, str) and name.startswith(prefix)), "")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", binding_id):
        raise ValueError("A Dataplex assignment does not belong to the selected native data domain.")
    # Return the native target as metadata. A binding may intentionally include a resource from another project.
    target = row.get("resource")
    if (not isinstance(target, str) or not re.fullmatch(r"//[a-z0-9.-]+\.googleapis\.com/[^?#\s]+", target)
            or any(part in ("", ".", "..") for part in target[2:].split("/"))):
        raise ValueError("Dataplex returned an invalid full Google resource name for a binding.")
    return {"name": binding + "/bindings/" + binding_id, "uid": _uid(row), "resource": target}


async def discover(api, *, project=None, location=None, native_id=None):
    """Return individual revisions; failed/inaccessible scopes are explicit in diagnostics."""
    projects = _choices(project, "PROJECTS", PROJECT)
    locations = _choices(location, "LOCATIONS", LOCATION)
    if native_id is not None and (not project or not location or not DOMAIN.fullmatch(native_id)):
        raise ValueError("A native data domain needs its project, location and exact ID.")
    diagnostics = []
    native_domains, native_coverage = [], []
    throttle = asyncio.Semaphore(8)

    def note(operation, proj, region, reason, status=None, failures=None, **scope):
        item = dict(operation=operation, project=proj, location=region, reason=reason, status=status, **scope)
        if item not in diagnostics:
            diagnostics.append(item)
        if failures is not None:
            failures.append(item)

    def unknown_alias(reported, pid, number, operation, region, failures=None):
        if not isinstance(reported, str) or not PROJECT.fullmatch(reported) or reported in (pid, number):
            return False
        if (number is None and reported.isdigit()) or (pid.isdigit() and not reported.isdigit()):
            note(operation, pid, region,
                 "PROJECT_ALIAS_UNVERIFIED: resourcemanager.projects.get is needed to verify this project's ID and number.",
                 failures=failures)
            return True
        return False

    def name_project(row):
        name = row.get("name")
        parts = name.split("/", 2) if isinstance(name, str) else []
        return parts[1] if len(parts) == 3 and parts[0] == "projects" else None

    async def request(url, params, operation, proj, region, failures=None, **scope):
        try:
            async with throttle:
                return await api.get(url, params=params)
        except GoogleAPIError as exc:
            # BigQuery also returns HTTP 400 for datasets.list on a project where its API is disabled.
            if not (_optional_failure(exc) or operation == "datasets.list" and exc.status == 400):
                raise
            note(operation, proj, region, exc.reason or "GOOGLE_REQUEST_FAILED", exc.status, failures, **scope)
            return None

    async def listing(url, params, key, operation, proj=None, region=None, failures=None):
        rows, seen, token = [], set(), ""
        while True:
            page = await request(url, {**params, **({"pageToken": token} if token else {})}, operation, proj, region, failures)
            if page is None:
                return rows
            values = page.get(key, [])
            if not isinstance(values, list) or any(not isinstance(v, dict) for v in values):
                raise ValueError("Google returned an invalid catalog directory page.")
            rows.extend(values)
            for field in ("unreachable", "unreachableLocations"):
                unreachable = page.get(field, [])
                if not isinstance(unreachable, list) or any(not isinstance(x, str) for x in unreachable):
                    raise ValueError("Google returned an invalid list of unavailable locations.")
                for unavailable in unreachable:
                    region_id = unavailable.rsplit("/", 1)[-1].lower()
                    if LOCATION.fullmatch(region_id) and locations and region_id not in locations:
                        continue
                    note(operation, proj, unavailable, "UNREACHABLE", failures=failures)
            token = page.get("nextPageToken", "")
            if not isinstance(token, str) or token in seen:
                raise ValueError("Google returned an inconsistent directory continuation token.")
            if not token:
                return rows
            seen.add(token)

    async def describe_project(pid):
        row = await request(f"{CRM}/{pid}", {"fields": "name,projectId,state"}, "projects.get", pid, None)
        if row is None:
            # Direct access to a known project can be allowed independently of Resource Manager.
            return (pid, pid if pid.isdigit() else None)
        return _project_identity(row, pid) if row.get("state") == "ACTIVE" else None

    async def groups(pid, number, region):
        parent = f"projects/{pid}/locations/{region or '-'}"
        rows = await listing(f"{DATAPLEX}/{parent}/entryGroups",
                             {"pageSize": 1000, "filter": 'labels.kc_managed="semantic-curation"'},
                             "entryGroups", "entryGroups.list", pid, region)
        found = []
        for row in rows:
            labels = row.get("labels", {})
            if labels.get("kc_managed") != "semantic-curation" or labels.get("kc_schema") != "editorial-v1":
                continue
            snap = _identity(labels.get("kc_domain"), labels.get("kc_revision"), labels.get("kc_snapshot"))
            row_number = number
            reported = name_project(row)
            if (not row_number and labels.get("kc_completion") == "v1"
                    and isinstance(reported, str) and re.fullmatch(r"[0-9]{6,30}", reported)):
                loc, group = _resource(row["name"], pid, reported, region, "entryGroups")
                if group != group_id(snap["id"], snap["revision"]):
                    raise ValueError("The group ID does not match its domain and revision labels.")
                relative = f"locations/{loc}/entryGroups/{group}"
                exact = await request(f"{DATAPLEX}/projects/{pid}/{relative}", {"fields":"name,uid"},
                                      "entryGroups.get", pid, loc, domain_id=snap["id"], revision=snap["revision"])
                if exact is None:
                    continue
                if exact.get("uid") != _uid(row) or exact.get("name") not in (row["name"], f"projects/{pid}/{relative}"):
                    raise ValueError("The limited-IAM group lookup did not confirm the same Google resource.")
                row_number = reported
            if unknown_alias(reported, pid, row_number, "entryGroups.list", region):
                continue
            loc, group = _resource(row["name"], pid, row_number, region, "entryGroups")
            did, rev = snap["id"], snap["revision"]
            if group != group_id(did, rev):
                raise ValueError("The group ID does not match its domain and revision labels.")
            found.append({**snap, "project": pid, "project_number": row_number, "location": loc,
                          **completion_fields(labels),
                          "title": (row.get("displayName") or did).removesuffix(f" · revision {rev}"),
                          "scope_mode": "entry_group", "entry_group_uid": _uid(row),
                          "entry_group": f"projects/{pid}/locations/{loc}/entryGroups/{group}"})
        return found

    async def datasets(pid, number, failures):
        rows = await listing(f"{BIGQUERY}/projects/{pid}/datasets",
                             {"maxResults": 1000, "filter": "labels.kc_editorial:v1"},
                             "datasets", "datasets.list", pid, failures=failures)
        found = {}
        for row in rows:
            labels = row.get("labels", {})
            if labels.get("kc_editorial") != "v1":
                continue
            ref = row.get("datasetReference", {})
            if unknown_alias(ref.get("projectId"), pid, number, "datasets.list", None, failures):
                continue
            if ref.get("projectId") not in (pid, number) or not ref.get("projectId"):
                raise ValueError("BigQuery returned a snapshot dataset outside its requested project.")
            loc = row["location"].lower()
            if not LOCATION.fullmatch(loc):
                raise ValueError("BigQuery returned an invalid dataset location.")
            if locations and loc not in locations:
                continue
            dataset = ref["datasetId"]
            match = re.fullmatch(r"kc_[a-z0-9_]+_r([1-9][0-9]*)_[0-9a-f]{12}", dataset)
            if not match:
                raise ValueError("The labeled editorial dataset has an invalid revision-scoped ID.")
            snap = _identity(labels.get("kc_domain"), match[1], labels.get("kc_snapshot"))
            if snap["dataset"] != dataset:
                raise ValueError("The editorial dataset ID does not match its ownership labels.")
            descriptor = {**snap, "project": pid, "project_number": number, "location": loc, **completion_fields(labels)}
            if "creationTime" in row:
                descriptor["dataset_created"] = row["creationTime"]
            if dataset in found and found[dataset] != descriptor:
                raise ValueError("BigQuery returned conflicting identities for one editorial dataset.")
            found[dataset] = descriptor
        return found

    async def bound_dataset(pid, number, loc, candidate):
        dataset, revision, stamp = candidate["dataset"], candidate["revision"], candidate["snapshot"]
        scope = {"domain_id": candidate["id"], "revision": revision}
        metadata = await request(f"{BIGQUERY}/projects/{pid}/datasets/{dataset}",
            {"datasetView": "METADATA", "fields": "datasetReference,location,labels,creationTime"}, "datasets.get", pid, loc, **scope)
        if metadata is None:
            return None
        target = metadata.get("datasetReference") or {}
        if target.get("datasetId") != dataset or not target.get("projectId") or target["projectId"] not in (pid, number):
            raise ValueError("BigQuery returned metadata for a different bound dataset.")
        labels = metadata.get("labels") or {}
        if (labels.get("kc_editorial") != "v1" or labels.get("kc_snapshot") != stamp
                or str(metadata.get("location")).lower() != loc):
            note("datasets.get", pid, loc, "BOUND_DATASET_LABELS_OR_LOCATION_MISMATCH", **scope)
            return None
        if labels.get("kc_domain") != candidate["id"]:
            raise ValueError("The bound dataset does not match its editorial ownership labels.")
        return {**candidate, "project": pid, "location": loc, "project_number": number, **completion_fields(labels),
                **({"dataset_created": metadata["creationTime"]} if "creationTime" in metadata else {})}

    async def bindings(pid, number, loc, domain, eligible, dataset_failures):
        _, did = _resource(domain["name"], pid, number, loc, "dataDomains")
        binding = f"projects/{pid}/locations/{loc}/dataDomains/{did}"
        failures, found, assignments = [], [], {}
        unverified_publication = False
        url = f"{DATAPLEX}/{binding}/bindings"
        rows = await listing(url, {"pageSize": 100}, "dataDomainBindings", "dataDomainBindings.list", pid, loc, failures)
        for row in rows:
            if unknown_alias(name_project(row), pid, number, "dataDomainBindings.list", loc, failures):
                continue
            assignment = _assignment(row, binding, pid, number)
            name = assignment["name"]
            if name in assignments:
                if assignments[name] != assignment:
                    raise ValueError("Dataplex returned conflicting identities for a native binding.")
                continue
            assignments[name] = assignment
            ref = re.fullmatch(r"//bigquery\.googleapis\.com/projects/([^/]+)/datasets/([a-zA-Z0-9_]+)",
                               assignment.get("resource", ""))
            if not ref or ref[1] not in (pid, number):
                continue
            if ref[2] not in eligible:
                stamp = name.removeprefix(binding + "/bindings/dataset-")
                parts = STAMP.fullmatch(stamp) and re.fullmatch(
                    r"kc_([a-z][a-z0-9_]{0,62})_r([1-9][0-9]{0,18})_" + stamp[:12], ref[2])
                if not parts:
                    continue
                # A narrow dataset grant can differ from project listing access. The binding is a
                # lookup hint only; the dataset's own location, ownership and digest must match.
                candidate = _identity(parts[1].replace("_", "-"), parts[2], stamp)
                descriptor = await bound_dataset(pid, number, loc, candidate)
                if descriptor is None:
                    unverified_publication = True
                    continue
                eligible[ref[2]] = descriptor
            snap = eligible[ref[2]]
            expected = binding + "/bindings/dataset-" + snap["snapshot"]
            if name != expected:
                # A manually created native binding can target an editorial dataset without publishing its records.
                continue
            found.append({**snap, "scope_mode": "data_domain", "title": domain.get("displayName") or snap["id"],
                          "binding": binding, "uid": _uid(domain), "assignment": expected,
                          "assignment_uid": assignment["uid"]})
        unknown = bool(failures or unverified_publication or dataset_failures and any(
            r["resource"].startswith("//bigquery.googleapis.com/") for r in assignments.values()))
        native_domains.append({
            "id": did, "title": domain.get("displayName") or did, "project": pid, "project_number": number,
            "location": loc, "revision": None, "scope_mode": "native_domain", "state": "native_domain",
            "editorial_status": "published" if found else "unknown" if unknown else "unpublished",
            "publications_complete": not unknown,
            **({"publications": [{key: s[key] for key in ("id", "revision", "project", "location", "dataset")}
                                 for s in sorted(found, key=lambda s: (s["id"], -s["revision"]))]} if found else {}),
            "binding": binding, "uid": _uid(domain), "bindings_url": url,
            "bindings_complete": not failures, "bindings": [assignments[k] for k in sorted(assignments)],
        })
        return found

    async def exact_native(pid, number):
        # The caller already identified a Google resource. Look it up directly so
        # that an individual domain grant does not require listing its siblings.
        loc = locations[0]
        name = f"projects/{pid}/locations/{loc}/dataDomains/{native_id}"
        failed = []
        row = await request(f"{DATAPLEX}/{name}", {"fields": "name,uid,displayName"},
                            "dataDomains.get", pid, loc, failed)
        if row is None:
            return []
        owner = name_project(row)
        if (not number and isinstance(owner, str) and PROJECT.fullmatch(owner) and owner.isdigit()
                and row.get("name") == f"projects/{owner}/locations/{loc}/dataDomains/{native_id}"):
            number = owner  # A get of the exact path can resolve a canonical project number.
        actual_loc, actual_id = _resource(row.get("name"), pid, number, loc, "dataDomains")
        if (actual_loc, actual_id) != (loc, native_id):
            raise ValueError("Google returned a different native data domain.")
        eligible = {}
        return await bindings(pid, number, loc, row, eligible, failed)

    async def formal(pid, number, loc, eligible, dataset_failures):
        failures = []
        rows = await listing(f"{DATAPLEX}/projects/{pid}/locations/{loc}/dataDomains", {"pageSize": 100},
                             "dataDomains", "dataDomains.list", pid, loc, failures)
        distinct = {}
        for row in rows:
            if unknown_alias(name_project(row), pid, number, "dataDomains.list", loc, failures):
                continue
            _, did = _resource(row.get("name"), pid, number, loc, "dataDomains")
            if did in distinct and _uid(distinct[did]) != _uid(row):
                raise ValueError("Dataplex returned conflicting UIDs for one native data domain.")
            distinct[did] = row
        native_coverage.append({"project": pid, "location": loc, "directory_complete": not failures})
        pages = await asyncio.gather(*(bindings(pid, number, loc, row, eligible, dataset_failures)
                                       for row in distinct.values()))
        return [s for page in pages for s in page]

    async def scan(pid, number):
        dataset_failures = []
        group_pages, eligible = await asyncio.gather(
            asyncio.gather(*(groups(pid, number, loc) for loc in locations or [None])), datasets(pid, number, dataset_failures))
        found = {}
        for page in group_pages:
            for group in page:
                key = (group["location"], group["id"], group["revision"])
                dataset = eligible.get(group["dataset"])
                if dataset and (dataset["snapshot"], dataset["location"]) != (group["snapshot"], group["location"]):
                    raise ValueError("The editorial entry group and its dataset have conflicting identities.")
                if dataset:
                    group = {**group, **merge_completion(group, dataset)}
                    if "dataset_created" in dataset:
                        group["dataset_created"] = dataset["dataset_created"]
                if key in found and found[key] != group:
                    raise ValueError("Multiple entry groups claim the same regional domain revision.")
                found[key] = group
        # DataDomain listing is regional. Every supported formal snapshot has a labeled BigQuery dataset.
        regional = {loc: {} for loc in locations or {g["location"] for g in found.values()}}
        for dataset, snap in eligible.items():
            regional.setdefault(snap["location"], {})[dataset] = snap
        domains = await asyncio.gather(*(formal(pid, number, loc, data, dataset_failures) for loc, data in regional.items()))
        formal_snapshots = {}
        merged_groups = set()
        for page in domains:
            for snap in page:
                key = (snap["location"], snap["id"], snap["revision"])
                stamp_key = (*key, snap["snapshot"])
                group = found.get(key)
                if group and group["snapshot"] == snap["snapshot"]:
                    snap = {**group, **snap, **merge_completion(group, snap)}
                    merged_groups.add(key)
                existing = formal_snapshots.get(stamp_key)
                if existing and existing != snap:
                    raise ValueError("Multiple native bindings claim the same physical Google publication.")
                formal_snapshots[stamp_key] = snap
        # A native data domain may bind multiple publication datasets for the same editorial revision.
        return [group for key, group in found.items() if key not in merged_groups] + list(formal_snapshots.values())

    if projects:
        identities = await asyncio.gather(*(describe_project(pid) for pid in projects))
    else:
        active = await listing(CRM + ":search", {"query": "state:ACTIVE", "pageSize": 100,
                               "fields": "projects(name,projectId,state),nextPageToken"}, "projects", "projects.search")
        identities = [_project_identity(row) for row in active if row.get("state") == "ACTIVE"]
        if not identities:
            try:
                current = await api.current_project()
            except GoogleAPIError as exc:
                if (exc.service, exc.reason) != ("gcloud", "PROJECT_UNSET"):
                    raise
                current = None
            if current and PROJECT.fullmatch(current):
                identities = [await describe_project(current)]
    by_project = {}
    for identity in (identity for identity in identities if identity):
        pid, number = identity
        if number and by_project.get(pid) not in (None, number):
            raise ValueError("Resource Manager returned conflicting numbers for one project.")
        by_project[pid] = number or by_project.get(pid)
    scan_home = exact_native if native_id else scan
    pages = await asyncio.gather(*(scan_home(pid, number) for pid, number in by_project.items()))
    async def committed(snap):
        if "completion_protocol" not in snap:
            return snap
        proj, loc = snap["project"], snap["location"]
        scope = {"domain_id": snap["id"], "revision": snap["revision"], "table": "publication_receipt_v1"}
        try:
            async with throttle:
                return await verified_completion(api, snap)
        except GoogleAPIError as exc:
            if not _optional_failure(exc):
                raise
            native = exc.service == "dataplex.googleapis.com"
            operation = ("dataDomains.get" if snap["scope_mode"] == "data_domain" else "entryGroups.get") if native else "tables.get"
            state = "incomplete" if exc.status == 404 and not native else "unverified"
            note(operation, proj, loc, exc.reason, exc.status, publication_state=state, **scope)
        except CompletionError as exc:
            note("tables.get", proj, loc, exc.reason, publication_state="invalid", **scope)
        return None

    validated = await asyncio.gather(*(committed(snap) for page in pages for snap in page))
    snapshots = sorted((snap for snap in validated if snap is not None),
                       key=lambda s: (s["project"], s["location"], s["id"], -s["revision"], s["dataset"]))
    verified = {(s["project"], s["location"], s["id"], s["revision"], s["dataset"], s.get("binding")) for s in snapshots}
    kept_native = []
    for domain in native_domains:
        candidates = domain.get("publications", [])
        available = [row for row in candidates if (row["project"], row["location"], row["id"], row["revision"],
                                                    row["dataset"], domain["binding"]) in verified]
        if available:
            domain["publications"] = available
            if not native_id:
                continue
        elif candidates:
            domain.pop("publications")
            domain["editorial_status"] = "unknown"
        if len(available) != len(candidates):
            domain["publications_complete"] = False
        kept_native.append(domain)
    native_domains = kept_native
    diagnostics.sort(key=lambda d: (d["project"] or "", d["location"] or "", d["operation"], str(d["reason"]),
                                    d.get("domain_id", ""), d.get("revision", 0)))
    native_domains.sort(key=lambda d: (d["project"], d["location"], d["id"]))
    native_coverage.sort(key=lambda d: (d["project"], d["location"]))
    return {"snapshots": snapshots, "native_domains": native_domains, "native_coverage": native_coverage,
            "diagnostics": diagnostics, "complete": not diagnostics}
