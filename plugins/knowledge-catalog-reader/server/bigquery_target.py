"""Construct a BigQuery read for one verified v1 editorial page."""

import re
from urllib.parse import urlencode


TABLE = "editorial_content_v1"


def bigquery_target(data, domain, args):
    project, revision = data["project"], data["revision"]
    dataset = data["dataset"]
    prefix = f"//bigquery.googleapis.com/projects/{project}/datasets/"
    dataset_id = dataset.removeprefix(prefix)
    # The v1 publisher encodes the editorial domain, revision and digest in its dataset ID.
    stem = f"kc_{domain['id'].replace('-', '_')}_r{revision}_"
    if (not dataset.startswith(prefix) or not re.fullmatch(re.escape(stem) + r"[a-f0-9]{12}", dataset_id)
            or data["table"] != TABLE):
        raise ValueError("Google returned a table outside the selected domain snapshot.")
    table = f"{project}.{dataset_id}.{TABLE}"
    conditions = ["domain_id = @domain_id", "revision = @revision"]
    parameters = {"domain_id": domain["id"], "revision": revision}
    if args["status"] != "all":
        conditions.append("approval_status = @status")
        parameters["status"] = args["status"]
    if args["kind"] == "definition":
        conditions.append("is_definition")
    elif args["kind"] != "all":
        conditions.append("category = @kind")
        parameters["kind"] = args["kind"]
    if args.get("content_key") is not None:
        conditions.append("content_key = @content_key")
        parameters["content_key"] = args["content_key"]
    parameters.update(limit=args["limit"], offset=args["offset"])
    if any(parameters[name] > 2**63 - 1 for name in ("revision", "limit", "offset")):
        raise ValueError("BigQuery revisions and page bounds must fit in INT64.")
    # Preserve the original six columns and include the editorial provenance for each version.
    sql = (f"SELECT content_key, category, label, approval_status, change, value_json, domain_id, revision, "
           f"approved_revision, content_sha256, description, is_definition, is_context FROM `{table}` "
           + "WHERE " + " AND ".join(conditions) + " ORDER BY content_key, approval_status LIMIT @limit OFFSET @offset")
    typed = [{"name": name, "parameterType": {"type": "INT64" if type(value) is int else "STRING"},
              "parameterValue": {"value": str(value)}} for name, value in parameters.items()]
    console = urlencode({"project": project, "p": project, "d": dataset_id, "t": TABLE, "page": "table"})
    job_project = data.get("query_project") or project
    if not re.fullmatch(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})", job_project):
        raise ValueError("Choose a valid BigQuery query project.")
    return {"table": table, "resource": dataset + "/tables/" + TABLE, "sql": sql, "parameters": parameters,
            "table_reference": {"projectId": project, "datasetId": dataset_id, "tableId": TABLE},
            "location": data["location"], "query_parameters": typed, "use_query_cache": False,
            "query_project": job_project, "query_endpoint": f"https://bigquery.googleapis.com/bigquery/v2/projects/{job_project}/queries",
            "console_url": "https://console.cloud.google.com/bigquery?" + console}
