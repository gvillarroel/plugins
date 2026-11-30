"""Validate the identity carried by a stored Google editorial publication receipt."""

import re


def storage_evidence(receipt, domain):
    from . import domain_google_completion as completion
    from .domain_google_editorial import TABLE
    from .domain_google_entries import group_name

    project, location, published = domain["project"], domain["location"], receipt["revision"]
    mode = receipt.get("scope_mode", "data_domain")
    if (type(published) is not int or not 1 <= published <= domain["revision"]
            or receipt.get("mode") not in ("published", "previously_published")):
        raise ValueError("Invalid completion revision.")
    index = receipt.get("native_entries")
    if mode == "entry_group":
        stamp = receipt["snapshot"]
        group = group_name(project, location, domain["id"], published, stamp)
        uid = receipt.get("entry_group_uid")
        if (receipt["entry_group"] != group or not isinstance(uid, str) or not uid.strip()
                or any(receipt.get(k) for k in ("binding", "uid", "assignment", "assignment_uid"))):
            raise ValueError("Invalid registered entry group.")
        if index is not None:
            suffix = re.escape(group.split("/", 2)[2])
            if (not isinstance(index, dict) or index.get("entry_group_uid") != uid
                    or not re.fullmatch(rf"projects/(?:{re.escape(project)}|[0-9]+)/{suffix}", index.get("entry_group", ""))):
                raise ValueError("The native index and published entry group identify different resources.")
    else:
        # Google can return a numeric project alias on the binding it created.
        parent = domain["binding"].split("/", 2)[2]
        assignment = re.fullmatch(rf"projects/(?:{re.escape(project)}|[0-9]+)/{re.escape(parent)}/bindings/dataset-([a-f0-9]{{24}})",
                                  receipt["assignment"])
        if not assignment or not receipt.get("assignment_uid"):
            raise ValueError("Invalid registered data domain binding.")
        stamp = assignment[1]
    dataset = f"kc_{domain['id'].replace('-', '_')}_r{published}_{stamp[:12]}"
    resource = f"//bigquery.googleapis.com/projects/{project}/datasets/{dataset}"
    digest, confirmation = receipt["row_sha256"][TABLE], receipt["confirmation"]
    if (receipt["resource"] != resource or (mode == "entry_group" and receipt.get("dataset") != dataset)
            or type(receipt["counts"][TABLE]) is not int or receipt["counts"][TABLE] < 0
            or not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[a-f0-9]{64}", confirmation)):
        raise ValueError("Invalid registered editorial table.")
    if index is not None and (not isinstance(index, dict) or index.get("row_sha256") != digest
                              or index.get("table_resource") != resource + "/tables/" + TABLE
                              or type(index.get("verified_count")) is not int
                              or index["verified_count"] != receipt["counts"][TABLE]):
        raise ValueError("The native index and the editorial table identify different snapshots.")
    if receipt.get("completion_protocol") is not None or "completion" in receipt:
        if receipt.get("completion_protocol") != completion.VERSION or receipt.get("completion") != completion.marker_pin(receipt):
            raise ValueError("The registered completion does not match its Google marker digest.")
    return dict(state="at_google_revision" if published == domain["revision"] else "local_ahead",
                google_revision=published, resource=resource, scope_mode=mode, editorial_row_sha256=digest,
                evidence="registered_publication_receipt", verification={
                    "tool": "read_google_domain_content", "arguments": {
                        "domain_id": domain["id"], "expected_revision": published,
                        "expected_confirmation": confirmation, "limit": 1}})
