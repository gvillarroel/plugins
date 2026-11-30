"""Make Reader calls from the registered identities of one editorial domain."""

from . import domain_home
from .domain_provider import validate_binding
from .domains import _revision


def reader_references(store, domain_id, expected_revision):
    with store._transaction() as conn:
        domain = store._visible_domain(conn, domain_id)
        _revision(domain, expected_revision)
    storage = domain["storage"]
    project, location = domain["project"], domain["location"]
    targets = []
    if storage["evidence"] == "registered_publication_receipt":
        revision = storage["google_revision"]
        targets.append({
            "kind": "publication",
            "arguments": {
                "reference": f"kc-domain://projects/{project}/locations/{location}/domains/{domain_id}",
                "project": project, "revision": revision, "origin": "google", "status": "approved", "kind": "source",
            },
            "match": {
                "dataset": storage["resource"],
                "writer_confirmation": storage["verification"]["arguments"]["expected_confirmation"],
            },
        })
    binding, uid = domain.get("binding"), domain.get("google_uid")
    if binding and uid:
        try:
            valid = validate_binding(binding)
        except ValueError:
            valid = None
        if valid and domain_home.binding_home(valid) == (project, location):
            targets.append({
                "kind": "native_domain",
                "arguments": {"reference": "kc-domain://" + valid, "project": project, "origin": "google"},
                "match": {"binding": valid, "uid": uid},
            })
    targets.append({
        "kind": "workspace",
        "arguments": {
            "reference": f"kc-domain://catalog/{domain_id}", "revision": expected_revision,
            "origin": "workspace", "status": "approved", "kind": "source",
            **({"project": project} if project else {}),
        },
        "requires": "same_editorial_workspace",
    })
    return {"domain_id": domain_id, "workspace_revision": expected_revision, "project": project, "location": location,
            "server": "knowledge-catalog-reader", "tool": "get_domain_consumption", "targets": targets}
