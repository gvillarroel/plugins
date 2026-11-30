# Read a Google catalog directly

The Reader can run with an authenticated Google Cloud CLI. It obtains an OAuth access token from the active gcloud configuration and calls Google Cloud Resource Manager, Knowledge Catalog (Dataplex) and BigQuery over HTTPS. The same mode works in a standalone Claude Desktop extension and a locally installed Codex plugin. It requires no managed Google MCP endpoint, curator installation, local domain database or Application Default Credentials.

## Select the connection

Set these environment variables on the process that launches the Reader. Claude Desktop accepts them in the server's `env` object. A remotely hosted Reader uses the gcloud configuration of its own process.

| Setting | Effect |
| --- | --- |
| `KC_READER_BACKEND=gcloud` | Always use the Google APIs with gcloud credentials. |
| `KC_READER_PROJECTS` | Default comma-separated hosting projects to discover. An explicit project selects the scope for that request. IAM controls access. |
| `KC_READER_LOCATIONS` | Default locations, such as `us-central1,europe-west1`. Select a location to discover formal Google data domains there. |
| `KC_READER_QUERY_PROJECT` | Project permitted to run BigQuery query jobs. By default the job runs in the publication's project and dataset location. |
| `GOOGLE_CLOUD_QUOTA_PROJECT` | Optional quota project sent in the Google request header. The active principal needs `serviceusage.services.use` on that project. |
| `KC_GCLOUD_PATH` | Absolute gcloud executable path for a desktop process with a different PATH. The Reader also checks standard Windows SDK installation directories. |

For a new local setup, run `gcloud auth login` and check the selected account with `gcloud auth list`. Existing authenticated configurations, including a configured impersonated service account, are used through `gcloud auth print-access-token`. Tokens stay on the Reader host and are refreshed during the session. [Google Cloud CLI access tokens](https://docs.cloud.google.com/sdk/gcloud/reference/auth/print-access-token)

In automatic mode, an explicitly configured HTTPS catalog has priority, followed by an installed curator. With neither configured, the Reader connects through gcloud. To require the curator or an existing hosted server, use `KC_READER_BACKEND=catalog`.

## Required access

| Operation | Google permission or role |
| --- | --- |
| Discover hosting projects | Cloud Resource Manager returns projects visible to the principal through `resourcemanager.projects.get`. [Project search](https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/search) |
| Discover editorial publications | Read the project's Dataplex entry groups and BigQuery dataset metadata. The Reader verifies domain, revision, snapshot label and resource identity. [Entry groups](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups/list) |
| Verify an indexed editorial row | Read entries and their aspects in the publication's Dataplex entry group. [Read an entry](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups.entries/get) |
| List the verified dataset's tables | Grant `bigquery.datasets.get` and `bigquery.tables.list` on the dataset, such as through BigQuery Metadata Viewer. Following a table's metadata link additionally uses `bigquery.tables.get`. The inventory requests metadata only. [Dataset metadata](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/get) · [List tables](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/tables/list) |
| Read an assigned native asset | List data domains in the selected location and their bindings. The binding list requires `dataplex.dataDomainBindings.list`. Reading the assigned asset itself uses that service's IAM. [Domain bindings](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains.bindings/list) |
| Read approved or pending versions and captured documents | BigQuery Data Viewer on the relevant datasets and BigQuery Job User on the job project cover the table-data and query-job permissions. Query billing follows the job project. [Run a BigQuery query](https://docs.cloud.google.com/bigquery/docs/running-queries) |

## Resolve and verify a read

1. Call `find_catalog_domains` with a project and an optional location. It returns a reference such as `kc-domain://projects/example-project/locations/us-central1/domains/research`. Save the returned reference when a short ID occurs in more than one project or region. Inspect `complete` and `diagnostics` to see which catalog calls succeeded. The result covers the principal's visible resources.
2. Call `get_domain_consumption` with that reference, `origin="google"` and the desired approval state. A verified publication returns its revision, native catalog identity, parameterized BigQuery query and source references. A formal Google data domain without a verified editorial publication returns its available bindings and editorial status. Native references use `/dataDomains/`.
3. Follow a record's `read_citation` call for its witness. When a captured text version is present, the Reader checks its SHA-256 in the published BigQuery `documents` table and returns the matching locator and character offset. An original URL and a verified captured passage are distinct results.

If a project has an inactive service or a denied list operation, examine the per-project diagnostic. If a query job is denied, select a permitted job project. A catalog entry group, a source URL and a native binding each identify a different resource; only a verified editorial snapshot supplies approval-state rows.
