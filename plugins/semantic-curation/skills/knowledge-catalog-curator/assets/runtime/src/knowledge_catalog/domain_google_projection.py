"""Published ontology rows for revision-scoped BigQuery snapshots."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .domain_google_export import _column
from .domain_google_import import rows_digest, wire_row
from .domain_rdf_graph import project_graph
from .domain_schema_review import (
    PUBLICATION_POLICY,
    publication_review,
    published_schema_model,
    relation_key,
    source_relation_witnesses,
)
from .domains import DomainStore

VERSION = "v1"
TABLE = "published_ontology_v1"
WITNESS = ("source_id", "sha256", "locator", "quote", "from_id", "predicate", "to_id")
OPTIONAL = ("concept_id", "label", "definition", "reason", "from_id", "predicate", "to_id")
SCHEMA = [
    _column("domain_id"),
    _column("domain_revision", "INTEGER"),
    _column("topic_id"),
    _column("topic_revision", "INTEGER"),
    _column("kind"),
    *(_column(k, mode="NULLABLE") for k in OPTIONAL),
    _column("in_diagram", "BOOLEAN", "NULLABLE"),
    _column("witnesses", "RECORD", "REPEATED", [_column(k) for k in WITNESS]),
]


def project_snapshot(domain_id, revision, project, dataset, bundles):
    """Use the same publication and graph rules as the RDF export and native map."""
    rows, topics = [], {}
    for topic_id, bundle in sorted(bundles.items()):
        topic_revision = bundle["analysis_revision"]
        if (
            bundle["domain_id"] != domain_id
            or bundle["topic_id"] != topic_id
            or type(topic_revision) is not int
            or not 1 <= topic_revision <= revision
        ):
            raise ValueError("The topic belongs to a different domain or snapshot revision.")
        review = publication_review(bundle)
        if review["status"] == "failed":
            raise ValueError("The topic fails schema review.")
        reviewed = review["status"] == "passed"
        topics[topic_id] = {"revision": topic_revision, "status": "published" if reviewed else "unreviewed"}
        if not reviewed:
            continue
        common = {
            "domain_id": domain_id,
            "domain_revision": revision,
            "topic_id": topic_id,
            "topic_revision": topic_revision,
            **dict.fromkeys(OPTIONAL),
            "in_diagram": None,
            "witnesses": [],
        }
        graph = project_graph(bundle, include_evidence=False)
        rows.extend(
            {
                **common,
                "kind": "class",
                "concept_id": n["id"],
                "label": n["label"],
                "definition": n["definition"],
            }
            for n in graph["nodes"]
        )
        rows.extend(
            {**common, "kind": "omission", "concept_id": n["id"], "label": n["label"], "reason": n["reason"]}
            for n in graph["omitted_nodes"]
        )
        visible = {relation_key(e) for e in graph["edges"]}
        by_source = source_relation_witnesses(bundle)
        for edge in published_schema_model(bundle, publication=review)["relations"]:
            proofs = [by_source[r["source_id"], *relation_key(r)] for r in edge["evidence"]]
            rows.append(
                {
                    **common,
                    "kind": "relation",
                    **{k: edge[k] for k in ("from_id", "predicate", "to_id")},
                    "in_diagram": relation_key(edge) in visible,
                    "witnesses": [{k: w[k] for k in WITNESS} for w in proofs],
                }
            )
    manifest = {
        "version": VERSION,
        "table": TABLE,
        "policy": PUBLICATION_POLICY,
        "domain_id": domain_id,
        "domain_revision": revision,
        "project": project,
        "dataset": dataset,
        "topics": topics,
        "rows": len(rows),
        "row_sha256": rows_digest(wire_row(SCHEMA, row) for row in rows),
    }
    return manifest, rows


def read_google_projection(
    store,
    domain_id,
    expected_revision,
    receipt,
    *,
    layer="topics",
    topic_id=None,
    topic_revision=None,
    predicate=None,
    offset=0,
    limit=20,
    session=None,
):
    """Read a registered domain and revision through the same verification as a restore."""
    from .domain_google_restore import _restore_google

    if (
        not isinstance(receipt, dict)
        or type(expected_revision) is not int
        or (domain_id, expected_revision) != (receipt.get("domain_id"), receipt.get("revision"))
    ):
        raise ValueError("The receipt must match the requested domain and revision.")
    if receipt.get("scope_mode") == "entry_group":
        from .domain_google_query import _published_receipt

        receipt, _ = _published_receipt(store, domain_id, expected_revision, receipt)
    else:
        local = store.open_domain(domain_id)["domain"]
        if not local.get("google_uid") or (local["google_uid"], local["binding"]) != (
            receipt.get("uid"), receipt.get("binding")
        ):
            raise ValueError("The receipt must match the Google identity registered to this local domain.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Use a nonnegative offset and a limit between 1 and 50.")
    if layer not in {"topics", "classes", "relations", "omissions", "graph"}:
        raise ValueError("Choose topics, classes, relations, omissions or graph.")
    if predicate is not None and layer not in {"relations", "graph"}:
        raise ValueError("Choose a graph or relations layer to filter by a predicate.")
    if layer == "topics" and (topic_id is not None or topic_revision is not None):
        raise ValueError("The topics index accepts a domain and domain revision.")
    if layer != "topics" and (not topic_id or type(topic_revision) is not int):
        raise ValueError("Select a topic and its exact revision.")
    with TemporaryDirectory(prefix="kc-read-google-") as folder:
        scratch = DomainStore(Path(folder) / "snapshot.sqlite3")
        info = _restore_google(scratch, receipt, session=session, read_projection=True)
    result = {
        "domain_id": domain_id,
        "domain_revision": expected_revision,
        "layer": layer,
        "projection_version": VERSION,
        "origin": info["origin"],
        "offset": offset,
    }
    if layer == "topics":
        rows = [{"topic_id": k, **v} for k, v in sorted(info["manifest"]["topics"].items())]
    else:
        topic = info["manifest"]["topics"].get(topic_id)
        if not topic or topic["revision"] != topic_revision:
            raise ValueError("The topic or its revision differs from the verified snapshot.")
        if topic["status"] != "published":
            raise ValueError("This topic has no reviewed published schema.")
        scoped = [
            r for r in info["rows"] if r["topic_id"] == topic_id and r["topic_revision"] == topic_revision
        ]
        result.update(topic_id=topic_id, topic_revision=topic_revision)
        if layer in {"classes", "omissions"}:
            kind = "class" if layer == "classes" else "omission"
            rows = sorted(
                (r for r in scoped if r["kind"] == kind),
                key=lambda r: (r["label"].casefold(), r["concept_id"]),
            )
        else:
            rows = sorted(
                (
                    r
                    for r in scoped
                    if r["kind"] == "relation"
                    and (predicate is None or r["predicate"] == predicate)
                    and (layer == "relations" or r["in_diagram"])
                ),
                key=relation_key,
            )
            if layer == "graph":
                # Nodes are computed per page, including when a predicate matches zero edges.
                ends = {r[k] for r in rows[offset : offset + limit] for k in ("from_id", "to_id")}
                result["nodes"] = sorted(
                    (r for r in scoped if r["kind"] == "class" and r["concept_id"] in ends),
                    key=lambda r: r["concept_id"],
                )
    stop = offset + limit
    return {
        **result,
        "rows": rows[offset:stop],
        "total": len(rows),
        "next_offset": stop if stop < len(rows) else None,
    }
