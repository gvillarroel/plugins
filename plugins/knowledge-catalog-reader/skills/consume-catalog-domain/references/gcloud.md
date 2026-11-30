# Read a Google catalog directly

The Reader can run with an authenticated Google Cloud CLI. It obtains an OAuth access token from the active gcloud configuration and calls Google Cloud Resource Manager, Knowledge Catalog (Dataplex) and BigQuery over HTTPS. The same mode works in a standalone Claude Desktop extension and a locally installed Codex plugin. It requires no managed Google MCP endpoint, curator installation, local domain database or Application Default Credentials.

## Select the connection

New publications carry the `kc_completion=v1` label from creation. The Reader accepts a revision after a BigQuery metadata read verifies its final, empty `publication_receipt_v1` table, the manifest checksum, its domain, dataset, revision, scope ownership, table counts and digest fields. Publication writes create this receipt after the data and native catalog entries pass the publisher’s checks. The Reader does not rescan table contents during discovery. A missing or unreadable receipt excludes that candidate revision and leaves its domain history marked partial. The diagnostic distinguishes a missing receipt from a permission failure. Older publications without the protocol label retain their existing read path and expose `completion.state=legacy_unmarked`. A verified new revision exposes `completion.state=receipt_verified` with its Google table and checksum.

Each MCP tool call or domain-resource read obtains an access token from the active gcloud configuration. Signing in, signing out or switching accounts takes effect on the next read. All Google requests for that read use one token. If Google rejects an expired token, the Reader discards the partial results and retries the read once with a renewed credential. An HTTP 403 retains Google's permission error.

The Reader submits its editorial and document queries with `useQueryCache=false` so BigQuery evaluates current access to protected columns. BigQuery can charge for the bytes processed on repeated reads. Directory discovery and table metadata use their respective REST APIs. [BigQuery result caching and column-level access](https://docs.cloud.google.com/bigquery/docs/cached-results#impact_of_column-level_security)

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

When you know the formal Google resource, pass `kc-domain://projects/PROJECT/locations/REGION/dataDomains/DOMAIN` directly to `get_domain_consumption`. The Reader gets that one data domain and lists its own bindings. It requests BigQuery metadata for same-project datasets with the publisher's binding format. No project-wide dataset or domain listing is required for this lookup. The response distinguishes verified publications, ordinary bound resources, and incomplete inventories. Open a verified publication to query its editorial rows with your BigQuery permissions. [Get a data domain](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains/get) · [Get dataset metadata](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/get)

| Operation | Google permission or role |
| --- | --- |
| Discover hosting projects | Cloud Resource Manager returns projects visible to the principal through `resourcemanager.projects.get`. [Project search](https://docs.cloud.google.com/resource-manager/reference/rest/v3/projects/search) |
| Discover editorial publications | Read the project's Dataplex entry groups and BigQuery dataset metadata. The Reader verifies domain, revision, snapshot label and resource identity. [Entry groups](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups/list) |
| Verify an indexed editorial row | Read entries and their aspects in the publication's Dataplex entry group. [Read an entry](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups.entries/get) |
| List the verified dataset's tables | Grant `bigquery.datasets.get` and `bigquery.tables.list` on the dataset, such as through BigQuery Metadata Viewer. Following a table's metadata link additionally uses `bigquery.tables.get`. The inventory requests metadata only. [Dataset metadata](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/get) · [List tables](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/tables/list) |
| Read an assigned native asset | List data domains in the selected location and their bindings. The binding list requires `dataplex.dataDomainBindings.list`. Reading the assigned asset itself uses that service's IAM. [Domain bindings](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains.bindings/list) |
| Read approved or pending versions and captured documents | BigQuery Data Viewer on the relevant datasets and BigQuery Job User on the job project cover the table-data and query-job permissions. Query billing follows the job project. [Run a BigQuery query](https://docs.cloud.google.com/bigquery/docs/running-queries) |

## Resolve and verify a read

An editorial domain header lists `available_revisions` newest first for that project's regional domain. `revision` is the newest publication the current identity could see. `revision_discovery="complete"` means the regional listings returned all their pages. If Google skipped a requested location, denied a page or exhausted its network retries, the affected header reports `partial` and its `revision_diagnostics`. Other project and region results remain available. A `kc-snapshot://` resource reports `pinned` because it checks only the referenced publication.

1. Call `find_catalog_domains` with a project and an optional location. It returns a reference such as `kc-domain://projects/example-project/locations/us-central1/domains/research`. Save the returned reference when a short ID occurs in more than one project or region. Inspect `complete` and `diagnostics` to see which catalog calls succeeded. The result covers the principal's visible resources.
2. Call `get_domain_consumption` with that reference, `origin="google"` and the desired approval state. A verified publication returns its revision, native catalog identity, parameterized BigQuery query and source references. A formal Google data domain without a verified editorial publication returns its available bindings and editorial status. Native references use `/dataDomains/`.
3. Follow a record's `read_citation` call for its witness. When a captured text version is present, the Reader checks its SHA-256 in the published BigQuery `documents` table and returns the matching locator and character offset. An original URL and a verified captured passage are distinct results.

If a project has an inactive service or a denied list operation, examine the per-project diagnostic. If a query job is denied, select a permitted job project. A catalog entry group, a source URL and a native binding each identify a different resource; only a verified editorial snapshot supplies approval-state rows.

### Read two domains with the same ID

Suppose two projects publish a domain named `research`. Run `find_catalog_domains` once per project and location. Use each returned `reference` in a separate `get_domain_consumption` call. In this example each home has its own verified revision.

| Hosting project | Reader reference | Other arguments to `get_domain_consumption` |
| --- | --- | --- |
| `research-east` | `kc-domain://projects/research-east/locations/us-central1/domains/research` | `revision=7, origin="google", status="approved"` |
| `research-west` | `kc-domain://projects/research-west/locations/europe-west1/domains/research` | `revision=4, origin="google", status="approved"` |

Keep each result's project, location and revision with its records and continuation calls. For a comparison, pass each reference and its own revision separately to `get_catalog_counts`.

## IAM for reading and publishing

### Read live lineage with the companion domain MCP

In **Semantic Curation**, call `read_google_lineage` with the workspace `domain_id` and `expected_revision`. Include a synchronized BigQuery `source_id` to trace that table. Omitting it selects the registered Google publication for the specified revision and starts at its `editorial_content_v1` table. The curator authenticates with `KC_GOOGLE_AUTH=gcloud`. The service returns current lineage observations. A publication revision identifies the table being traced.

| Lookup | Verification permissions for the gcloud principal |
| --- | --- |
| Either route | Grant `datalineage.locations.searchLinks` on the request parent and `datalineage.events.get` in the projects holding the lineage events. The request parent uses the selected table's project and location. Google can return links from several event projects. [Search links](https://docs.cloud.google.com/knowledge-catalog/docs/reference/data-lineage/rest/v1/projects.locations/searchLinks) |
| Synchronized source | Grant `dataplex.dataDomains.get` on the bound DataDomain and `dataplex.projects.search` on its hosting project. The principal must be able to discover the selected table and each visible neighbor. The curator checks exact entries returned by a search scoped to that DataDomain against its synchronized sources. [Get a data domain](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains/get) · [Search catalog entries](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations/searchEntries) |
| Registered publication, either scope | Grant `resourcemanager.projects.get` on the publication project, `bigquery.datasets.get` on the snapshot dataset and `bigquery.tables.get` on its editorial table and candidate neighbor tables. The curator verifies ownership and table metadata, then applies the scope check below. [Get a project](https://docs.cloud.google.com/resource-manager/reference/rest/v1/projects/get) · [Get a dataset](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/get) · [Get a table](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/tables/get) |
| Publication owned by an entry group | Also grant `dataplex.entryGroups.get` on the receipt's exact group. The curator verifies its UID and ownership labels. [Get an entry group](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups/get) |
| Publication assigned to a formal Google data domain | Also grant `dataplex.dataDomains.get` on the receipt's domain and `dataplex.dataDomainBindings.get` on its exact dataset binding. The curator verifies both UIDs and the assigned dataset. [Get a data domain](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains/get) · [Get a binding](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains.bindings/get) |

Grant `serviceusage.services.use` on the quota project sent by the curator's gcloud session. The curator uses `GOOGLE_CLOUD_QUOTA_PROJECT` when configured and otherwise uses the project selected for each session. A cross-project lookup can open sessions for both the domain's project and the table's project. [Set a quota project](https://docs.cloud.google.com/docs/quotas/set-quota-project)

For example, the curator workspace can bind `research` to the Google data domain in `research-east/us-central1` and synchronize a source for `bigquery:analytics-warehouse.papers.citations` in `analytics-warehouse/us-east1`. Open the workspace domain, check its Google binding, and copy the source ID and current revision. With the following example values, this call traces the table's inputs through the domain MCP.

```json
{
  "name": "read_google_lineage",
  "arguments": {
    "domain_id": "research",
    "expected_revision": 9,
    "source_id": "gcp-1164d681a57d02795e20385fd1fb8940",
    "direction": "upstream",
    "limit": 25
  }
}
```

The response exposes both endpoints of each verified link. `omitted_links` counts withheld links on the current page. Continue with the returned `next_page_token` and the same arguments even when the current page has zero visible links. A `SERVICE_DISABLED` response identifies a service that could not answer the query.

### Share one physical publication with a reader

1. A caller with discovery access opens the project-qualified `/domains/` reference with `get_domain_consumption`, an explicit revision, and an approval filter that returns at least one record. For a pending-only revision, use `status="pending"` and `limit=1`. A verified entry-group publication includes a `snapshot_reference` beginning with `kc-snapshot://`.
   In the embedded card, expand **Snapshot reference** beneath the BigQuery table and choose **Copy snapshot reference**.
2. Give that reference to the consumer. On the gcloud connection, pass it unchanged as the `reference` argument of `get_domain_consumption`, or use MCP `resources/read` to verify its header. The consumer chooses an approval filter independently. Its returned record, count, asset and continuation calls retain the pinned reference. Google evaluates the recipient's IAM permissions on every read.
3. Each lookup verifies the exact entry group's Google UID and snapshot labels, the logical owner of its named editorial entry and the BigQuery dataset's identity, region and fingerprint. When the native entry type carries a numeric project alias, a second exact group read validates its UID. This route skips project, group, dataset and data-domain listings and works without `resourcemanager.projects.get`.

To resolve the pin, grant `dataplex.entryGroups.get` and `dataplex.entries.get` on the publication's entry group, plus `bigquery.datasets.get` on its dataset. Google's `dataplex.entries.getData` permission also applies to aspects classified as data. Reading editorial rows additionally requires `bigquery.jobs.create` in the query project and `bigquery.tables.getData` on the selected table. Asset inventory and cited documents use their corresponding permissions in the table above. [Entry group IAM](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups/get) · [Entry and aspect IAM](https://docs.cloud.google.com/knowledge-catalog/docs/iam-permissions) · [Dataset IAM](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/datasets/get) · [Query IAM](https://docs.cloud.google.com/bigquery/docs/running-queries)

A pin identifies one concrete publication and stays at that revision. Listing other revisions or resolving the latest publication by editorial ID uses discovery. The project-qualified `/domains/` reference and a revision number alone omit both the dataset fingerprint and the logical owner. A formal data domain can use the same editorial index naming convention and may publish a dataset without an index. Use the formal domain's native reference for its bindings. An empty result page cannot supply the verified record needed to issue a new pin.

### Roles for curators and readers

The Reader uses the principal selected by `gcloud auth print-access-token`. For a common read-only installation, use Dataplex Catalog Viewer (`roles/dataplex.catalogViewer`) on the catalog resources, BigQuery Data Viewer (`roles/bigquery.dataViewer`) on the publication dataset, and BigQuery Job User (`roles/bigquery.jobUser`) on the project where queries run. To inspect formal data domains and their assignments, the Dataplex Data Domain Configuration Viewer role (`roles/dataplex.dataDomainViewer`) includes domain and binding reads. A custom role can grant the equivalent permissions at the appropriate scope. [Dataplex roles](https://docs.cloud.google.com/iam/docs/roles-permissions/dataplex) · [BigQuery query permissions](https://docs.cloud.google.com/bigquery/docs/running-queries)

Use the companion **Semantic Curation** plugin for changes. Set `KC_GOOGLE_AUTH=gcloud` on its process. Choose the domain's hosting project and region, preview the exact revision and destination, and apply its confirmed publication plan. The remote resources in that plan determine the publisher's required permissions.

| Part of the publication plan | Where the publisher needs access |
| --- | --- |
| Create the revision's BigQuery dataset | Grant `bigquery.datasets.create` on its hosting project. BigQuery User includes this permission. The dataset creator acquires ownership on that dataset. [Create datasets](https://docs.cloud.google.com/bigquery/docs/datasets) |
| Create, populate and verify the snapshot tables | The publisher needs table creation, data-write and readback access on the destination dataset. BigQuery Data Editor covers these table operations. [Create and use tables](https://docs.cloud.google.com/bigquery/docs/tables) |
| Create and verify the native index | The plan names the entry group, aspect type and entry type to create or reuse. It creates native entries using the entry and aspect types. Dataplex Catalog Admin is a predefined option for catalog setup. The permissions table describes the individual create, get and use permissions for a custom role. [Knowledge Catalog permissions](https://docs.cloud.google.com/knowledge-catalog/docs/iam-permissions) |
| Create a formal data domain or bind a dataset to one | The domain publisher needs permission to create the domain or manage its resource bindings. The dataset owner also authorizes the domain's IAM principal on that resource. Use the domain and dataset identified by the preview. [Create data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-create) · [Bind resources](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-resources) |

In a multi-project installation, check the catalog owner, dataset owner and query-job project independently. To verify a read with the intended IAM principal, ask for the exact domain revision's inventory, approval counts and a cited passage. These exercise metadata, query jobs and stored document access. Publication preview identifies the intended write operations. The confirmed apply and its receipt establish which writes completed.
