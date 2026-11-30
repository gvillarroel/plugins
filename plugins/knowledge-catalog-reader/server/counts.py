"""Count the approved, proposed and resulting editorial inventories of one Google revision."""

from assets import snapshot_read
from bigquery_target import TABLE
from google_assets import verified_dataset
from google_content import _parameters, _scope
from reader import KINDS, _publication_args, _tool


MEASURES = ("approved", "pending", "added", "modified", "deleted", "after_acceptance")
CATEGORIES = KINDS - {"all", "definition"}
FACETS = {"records", "definitions", "context"} | {"category/" + key for key in CATEGORIES}


async def read_counts(api, snapshot):
    scope = _scope(snapshot)
    await verified_dataset(api, snapshot, scope)
    table = f"{scope['project']}.{snapshot['dataset']}.{TABLE}"
    # Replacements can change classification or definition flags. Suppress the old row in
    # its original group, then count the proposed value in its own group.
    sql = f"""
        WITH versions AS (
          SELECT category, is_definition, is_context, content_key, approval_status, change, approved_revision,
                 COUNTIF(approval_status = 'approved') OVER (PARTITION BY content_key) AS approved_versions,
                 COUNTIF(approval_status = 'pending') OVER (PARTITION BY content_key) AS pending_versions
          FROM `{table}` WHERE domain_id = @domain_id AND revision = @revision
        ), classified AS (
          SELECT *, ARRAY_CONCAT(['records', CONCAT('category/', category)],
                    IF(is_definition, ['definitions'], []), IF(is_context, ['context'], [])) AS facets,
                 COALESCE(CHAR_LENGTH(content_key) <= 1024 AND
                    REGEXP_CONTAINS(content_key, r'^(domain|record|topic)(/[A-Za-z0-9_%-][A-Za-z0-9_.%-]*)+$')
                    AND category != '' AND is_definition IS NOT NULL AND is_context IS NOT NULL
                    AND CASE approval_status
                      WHEN 'approved' THEN change IS NULL AND approved_versions = 1
                           AND approved_revision BETWEEN 1 AND @revision AND pending_versions <= 1
                      WHEN 'pending' THEN approved_revision IS NULL AND pending_versions = 1 AND
                           ((change = 'added' AND approved_versions = 0) OR
                            (change IN ('modified', 'deleted') AND approved_versions = 1))
                      ELSE FALSE END, FALSE) AS valid
          FROM versions
        )
        SELECT @domain_id AS domain_id, @revision AS revision, facet, COUNTIF(NOT valid) AS invalid_versions,
               COUNTIF(approval_status = 'approved') AS approved, COUNTIF(approval_status = 'pending') AS pending,
               COUNTIF(change = 'added') AS added, COUNTIF(change = 'modified') AS modified,
               COUNTIF(change = 'deleted') AS deleted,
               COUNTIF(approval_status = 'approved' AND pending_versions = 0
                       OR approval_status = 'pending' AND change IN ('added', 'modified')) AS after_acceptance
        FROM classified, UNNEST(facets) AS facet GROUP BY facet ORDER BY facet"""
    rows = await api.query(scope["project"], scope["location"], sql, _parameters(
        {"domain_id": scope["domain_id"], "revision": scope["revision"]}))
    facets = {}
    for row in rows:
        facet = row["facet"]
        if (row["domain_id"] != scope["domain_id"] or row["revision"] != scope["revision"]
                or row["invalid_versions"] != 0 or facet in facets or facet not in FACETS):
            raise ValueError("The editorial counts contain an invalid scope, record pair or category.")
        counts = {key: row[key] for key in MEASURES}
        if (any(type(v) is not int or v < 0 for v in counts.values()) or
                counts["pending"] != counts["added"] + counts["modified"] + counts["deleted"]):
            raise ValueError("BigQuery returned inconsistent editorial counts.")
        facets[facet] = counts
    empty = dict.fromkeys(MEASURES, 0)
    categories = {category: facets["category/" + category] for category in sorted(CATEGORIES)
                  if "category/" + category in facets}
    total = facets.get("records", empty)
    if (any(sum(group[key] for group in categories.values()) != total[key] for key in MEASURES)
            or total["after_acceptance"] != total["approved"] + total["added"] - total["deleted"]
            or any(facets.get(facet, empty)[key] > total[key] for key in MEASURES for facet in ("definitions", "context"))):
        raise ValueError("The category counts do not reconcile with the Google snapshot total.")
    return {**scope, "origin": "google_bigquery_counts", "table": scope["dataset"] + "/tables/" + TABLE,
            "records": total, "definitions": facets.get("definitions", empty), "context": facets.get("context", empty),
            "categories": categories}


async def catalog_counts(call, reference, project=None, revision=None, expected_publication=None):
    data = await snapshot_read(call, reference, project, revision, "read_google_counts", expected_publication)
    if "state" in data:
        return data
    if data["origin"] != "google_bigquery_counts":
        raise ValueError("Google returned an unexpected origin for the editorial counts.")
    domain = data["domain"]
    scope = {"reference": domain["reference"], "project": domain["project"], "revision": data["revision"], "origin": "google",
             **_publication_args(domain, data["revision"])}
    data["read_category"] = _tool("get_domain_consumption", {**scope, "kind": "all", "status": "approved"},
                                  server="knowledge-catalog-reader")
    return {**data, "state": "catalog_counts"}
