# Query one Google revision from another application

Call `get_domain_consumption` with `origin="google"` and the domain reference. Set `status="approved"` for accepted content, or explicitly select `pending` or `all`. The returned `targets.bigquery` identifies the same page in BigQuery, whether the Google catalog scope is an entry group or a formal data domain. Save the tool's `structuredContent` object as UTF-8 `result.json`. These Python snippets run on Windows, macOS and Linux.

Read the table under an identity with BigQuery data access. Running a query also requires permission to create jobs in the job project. The examples bill the table's project and set a 20,000,000-byte ceiling. Use a job project authorized for your identity if billing belongs elsewhere. A 403 response identifies an access problem. Preserve the domain, revision and approval filter when retrying. [BigQuery query permissions](https://docs.cloud.google.com/bigquery/docs/running-queries#required_permissions)

Run this common setup at the start of each example.

```python
import json
from pathlib import Path

answer = json.loads(Path("result.json").read_text(encoding="utf-8-sig"))
target = answer["targets"]["bigquery"]
project = target.get("query_project") or target["table_reference"]["projectId"]
location = target["location"]
max_bytes = 20_000_000
```

### BigQuery CLI

Install the Google Cloud CLI with the `bq` component and authenticate with `gcloud auth login`. This invokes the CLI without shell-specific redirection and passes its parameters as a JSON file, preserving the integer and string types.

```python
import shutil
import subprocess
from tempfile import TemporaryDirectory

with TemporaryDirectory() as folder:
    params = Path(folder, "parameters.json")
    params.write_text(json.dumps(target["query_parameters"]), encoding="utf-8")
    subprocess.run(
        [shutil.which("bq") or "bq", "--project_id=" + project, "--location=" + location,
         "--format=json", "query", "--use_legacy_sql=false", "--nouse_cache",
         f"--maximum_bytes_billed={max_bytes}", "--parameter=" + str(params)],
        input=target["sql"], text=True, check=True,
    )
```

### Python client

Install `google-cloud-bigquery` in your Python environment and configure Application Default Credentials. On a developer machine you can use `gcloud auth application-default login`. [Application Default Credentials](https://docs.cloud.google.com/docs/authentication/provide-credentials-adc)

```python
from google.cloud import bigquery

config = bigquery.QueryJobConfig(
    use_legacy_sql=False,
    use_query_cache=False,
    maximum_bytes_billed=max_bytes,
    query_parameters=[bigquery.ScalarQueryParameter.from_api_repr(p)
                      for p in target["query_parameters"]],
)
with bigquery.Client(project=project, location=location) as client:
    for row in client.query(target["sql"], job_config=config).result():
        print(row["content_key"], row["approval_status"], row["value_json"])
```

### BigQuery REST API

Send the following JSON body by HTTP POST to `target["query_endpoint"]` with an OAuth access token for BigQuery. That endpoint creates the query job in the table's project. To use another job project, set the project segment of the endpoint to that project's ID. A dry run is available by adding `"dryRun": true` to the body.

```python
body = {
    "query": target["sql"],
    "parameterMode": "NAMED",
    "queryParameters": target["query_parameters"],
    "location": location,
    "useLegacySql": False,
    "useQueryCache": False,
    "maximumBytesBilled": str(max_bytes),
}
Path("query.json").write_text(json.dumps(body), encoding="utf-8")
print(target["query_endpoint"])
```

A completed REST response returns the column order in `schema.fields` and cell values in `rows[].f[].v`. If `jobComplete` is false, use `jobs.getQueryResults` with the returned job reference and location. Follow any REST `pageToken` to finish this SQL page. The reader's separate `next_page` requests the next ordered page of domain records. [BigQuery jobs.query](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/query) · [BigQuery jobs.getQueryResults](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/getQueryResults)

The returned SQL includes the domain ID, revision and approval state of each row. With `status="all"`, an approved value and a pending change to the same content key appear as two versions. A proposed deletion has a null `value_json`. The `definition` filter uses the editorial `is_definition` flag across categories. Use `target["console_url"]` to inspect the underlying table. Its preview includes every state in the snapshot. Use the parameterized query when you need the selected approval state.

For one published definition or other exact record, call `read_catalog_record`. Its `storage.query` includes an additional named `content_key` parameter, the job endpoint and the parameters for that version. Its `storage.table` is the table resource verified by the reader.

### Read one field of a large editorial value

Pass an optional `value_path` to `read_catalog_record` to return a subtree of the selected JSON `value`. For an editorial record stored as an array whose first item contains the record metadata, `/0/description` selects that description. Keep the exact reference, content key, revision, origin and approval state from the initial read. The Reader verifies the entire value and its ownership before selecting any field. `content_sha256` always identifies the complete published value.

Omit `value_path` for the original full response. Passing `""` explicitly selects the root. Array indexes start at zero. In a key, encode a literal slash as `~1` and a literal tilde as `~0`. The tool accepts the JSON string form of a pointer. [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901)

| `value_path_state` when a path is requested | Meaning |
| --- | --- |
| `resolved` | `value` contains the selected JSON subtree, including a stored JSON null. |
| `not_found` | The full value was verified. The path has no matching member or array element. |
| `unavailable` | The selected version is a deletion or holds only an approved digest. `value_state` identifies which case applies. |

Missing or ambiguous records retain their normal domain/record lookup response. A malformed pointer produces a tool error. Pointer selection reduces the response sent to the client. BigQuery still returns the single pinned record needed for verification.
