# Knowledge Catalog Reader

Ask “Where can I consume the approved context of `@knowledge-catalog`?” in a local Codex, ChatGPT Desktop Work or Claude conversation. The plugin resolves the domain against your connected catalog and answers with the resource to read, its revision and approval filter, and available source evidence.

In **ChatGPT Desktop Work**, open **Knowledge Catalog Reader** from the sidebar or as a tab in the conversation panel. The plugin's native settings can save the default Google Cloud project and location for this desktop profile. In **Claude Code**, install this marketplace plugin and enter `/catalog` to open the native Mod or `/catalog project PROJECT_ID REGION` to browse a specific catalog. [Native surfaces and setup](https://github.com/gvillarroel/plugins/blob/main/docs/knowledge-catalog-desktop.md#open-a-native-plugin-surface)

With the panel open, type **“Show the pending glossary for this domain”** or **“Open its approved ontology graph”** in the ChatGPT or Claude conversation. On a host with active-panel tools the Reader updates the displayed section. In Claude Code you can also type `/catalog view glossary pending` in the main prompt. [Chat commands and display behavior](https://github.com/gvillarroel/plugins/blob/main/docs/knowledge-catalog-desktop.md#control-the-open-view-from-chat)

| Tool | Use |
| --- | --- |
| `open_catalog_reader` | Open the embedded Reader first, then browse the directory by project and location. |
| `list_reader_projects` | List projects visible to the local Google identity, or the projects configured for a hosted connection. Follow the page token for more results. |
| `find_catalog_domains` | Find domain IDs by search text and optional hosting project. |
| `get_domain_consumption` | Resolve a reference and retrieve the scoped consumption route and matching records. |
| `read_catalog_citation` | Read a citation from a specific record version and verify it against its captured document when available. |
| `read_catalog_record` | Retrieve the exact published editorial value for one approved or proposed record, including its content digest. |
| `read_catalog_document` | Read the captured document behind a record by character range, with source locators and a continuation. |
| `list_catalog_assets` | List the actual tables in a domain revision and open their metadata or Google Cloud console pages. |
| `read_catalog_graph` | Open the scoped ontology of a stored analysis as concepts joined by directed, evidenced relationships. |
| `get_catalog_counts` | Compare approved and pending counts per category and see the resulting totals if all pending changes are accepted. |

## Install

Local marketplace and manual stdio installations use `uv` on the machine running the reader. The Claude Desktop extension declares the MCPB UV runtime. On first launch UV downloads the locked runtime dependencies and Python 3.12 if needed. For direct Google reads, use an authenticated `gcloud` installation and select the direct Google connection below. Google IAM determines the projects, entries, records and captured documents you can read. [Configure gcloud and IAM](skills/consume-catalog-domain/references/gcloud.md)

### Codex and ChatGPT Desktop Work

```sh
codex plugin marketplace add gvillarroel/plugins --ref main
codex plugin add knowledge-catalog-reader@gvillarroel-plugins
```

Enable **Knowledge Catalog Reader** in a local thread and ask **“Open Knowledge Catalog Reader using open_catalog_reader.”** The start screen appears before Google authentication or catalog discovery. Choose **Google publications** and pick a hosting project from **Available projects**. Set the region and select **Browse domains**. Use **More projects** for the next page or enter a project ID manually. This reads Google directly even if the local Curator workspace is empty. Use **Configured connection** to browse the existing local workspace or configured remote catalog. A hosted connector always uses its operator's identity.

Hosts with MCP Apps support show an inline card. Choose a domain by its ID and hosting project, open its BigQuery table or inspect the SQL and parameters. Expand a record to see its citations, open its original document, or switch approval states at the same revision. A workspace result identifies its local origin. Clients that display text return the same structured data.

The Google directory map counts editorial records by approval state for each publication. Select a number to open its records in that project's exact revision. **Taxonomy records** contain classifications and their asserted broader links. **Topic groups** organize the concepts used in a topic analysis. **Ontology records** are catalog entries, while **Topic concepts** and **Topic relations** are reviewed separately within an analysis. The connected graph can be opened from **Topic analyses**. Definitions count individual records that carry a definition flag, so one term can have several definitions across different record types.

Choose **Compare with another publication** to open two inventories side by side. Each column keeps its own project, region, revision and physical publication. **Full approval counts** shows additions, changes, removals and the projected totals. A workspace connection opens the current editorial review and identifies it as **Local workspace**.

Open the approved or pending **Taxonomy records** number to see its hierarchy. The card uses the broader target stored in each classification's published value and shows its recorded subtype. Select a term to open the exact record and its evidence. The summary identifies page-limited totals, unreadable classifications, cycles and parent records outside the current page or approval state.

In the ontology graph, **Analysis group** switches between the complete RDF graph and the concepts and arrows within one recorded group. Its summary counts links to other groups. The **Concept** and **Relationship** selectors work with the keyboard and touch. Select an arrow to inspect up to three cited passages from the stored analysis, each with its source, locator and captured file digest. Drag to pan, pinch to zoom, or focus the graph and use arrow keys, plus, minus and Home.

### Claude Code

```sh
claude plugin marketplace add gvillarroel/plugins
claude plugin install knowledge-catalog-reader@gvillarroel-plugins
```

Enter `/catalog` to see the available projects. Pick one to browse its domains, or use `/catalog project PROJECT_ID REGION` to open a known scope.

### Claude Desktop Chat connector

For a ready-to-install file, download [Knowledge Catalog Reader for Claude Desktop](https://github.com/gvillarroel/plugins/releases/download/knowledge-catalog-reader-v1.17.0/knowledge-catalog-reader.mcpb). See [Open Knowledge Catalog on another computer](https://github.com/gvillarroel/plugins/blob/main/docs/knowledge-catalog-desktop.md) for host-specific setup and the first-screen check.

Download the `knowledge-catalog-reader-mcpb` artifact from a successful main-branch Reader workflow, extract it and open `reader.mcpb` in Claude Desktop. The adjacent `reader.mcpb.sha256` contains the SHA-256 of the installer. Building the same checkout locally produces the same fingerprint. [Reader builds](https://github.com/gvillarroel/plugins/actions/workflows/knowledge-catalog-reader.yml?query=branch%3Amain)

In the extension settings, select **Use Google Cloud APIs directly** to read published domains with your signed-in gcloud account. Leave it unchecked to use your existing connection settings. **Google projects** accepts project IDs or numbers and **Google locations** accepts regions. Separate multiple entries with commas. Blank fields preserve your existing discovery settings. A project or location specified in an individual request takes precedence over the corresponding field.

If the desktop cannot find `gcloud`, enter its absolute path in **Google Cloud CLI executable**. On macOS or Linux, `command -v gcloud` prints it. On Windows, use `(Get-Command gcloud.cmd).Source` in PowerShell. Reopen the connection, ask **“Open Knowledge Catalog Reader”**, then select **Browse domains**.

To build the extension from a checkout, run this command from the repository root.

```sh
python plugins/knowledge-catalog-reader/scripts/package_desktop.py ./knowledge-catalog-reader.mcpb
```

For a manual installation, add the following member to `mcpServers` in Claude Desktop's configuration. Replace the example paths with the absolute paths to the installed reader. On Windows, a path such as `C:/Catalog Tools/knowledge-catalog-reader/server` works inside the JSON argument. Use the full path to `uv` if the desktop app has a different PATH. Reload Claude Desktop after saving.

```json
{
  "knowledge-catalog-reader": {
    "command": "uv",
    "args": [
      "run", "--isolated", "--locked", "--no-dev", "--python", "3.12",
      "--project", "/absolute/path/to/knowledge-catalog-reader/server",
      "python", "-E", "/absolute/path/to/knowledge-catalog-reader/server/main.py"
    ]
  }
}
```

### Hosted ChatGPT and Claude

Run the Reader as a Streamable HTTP MCP server behind your HTTPS ingress and connect the chat application to its `/mcp` endpoint. The operator signs in with OAuth. The server uses its own gcloud profile for Google reads. [Connect a hosted Reader](skills/consume-catalog-domain/references/hosted-reader.md)

## Choose the upstream catalog

Automatic selection uses a configured HTTPS catalog, an installed Semantic Curation workspace, or gcloud, in that order. An explicitly selected connection reports its own configuration and access errors. The gcloud connection discovers published domains directly through Google APIs. The curator connection also exposes local editorial work. For manual Claude Desktop configuration, use the connector's `env` object to pass these settings to its process.

| Setting | Use |
| --- | --- |
| `KC_READER_BACKEND` | Set `gcloud` for Google APIs, `catalog` for a hosted or installed curator, or `auto` for automatic selection. |
| `KC_READER_PROJECTS`, `KC_READER_LOCATIONS` | Optionally select a comma-separated set of Google projects and locations. [Standalone Google setup](skills/consume-catalog-domain/references/gcloud.md) |
| `KC_HOME` | Absolute path to the curator's workspace for local reads. The default is `~/.knowledge-catalog-curator`. |
| `KC_READER_PLUGIN_ROOT` | Absolute path to an installed Semantic Curation plugin. Set this to choose a specific installation or when automatic discovery cannot locate it. |
| `KC_READER_MCP_URL` | HTTPS URL of an existing Knowledge Catalog Domains MCP server. This directs the local reader to that remote catalog. |
| `KC_READER_MCP_TOKEN` | Access token for a remote catalog requiring bearer authentication. Set it in the reader process environment. |

The hosted connection uses the endpoint and operator credential supplied to the reader. For HTTP 401, renew the token for that endpoint, update the process environment and reload the reader. For HTTP 403, check the account, token audience and required scope with the catalog operator. An initial HTTP 404 points to the configured MCP URL. HTTP 429 or 503 reports the server's numeric retry delay when available. Retry the same domain and revision after that delay. The reader reconnects once after an interrupted read or an expired stateful session.

## Consume one domain

Use a short reference such as `@knowledge-catalog` or the full reference returned by discovery. A direct Google reference includes the hosting project and location, for example `kc-domain://projects/example-project/locations/us-central1/domains/knowledge-catalog`. Hosts supporting domain mentions can offer these references as you type. Exact titles are also accepted. A client can issue this MCP tool call directly.

```json
{
  "name": "get_domain_consumption",
  "arguments": {
    "reference": "kc-domain://catalog/knowledge-catalog",
    "kind": "context",
    "status": "approved",
    "limit": 10
  }
}
```

For a verified cloud snapshot, use the Google catalog resource and BigQuery table in `targets`. The parameterized query scopes reads to the domain ID, revision and approval state. Use `kind="source"` to list original sources. When another page is available, repeat the reader call in `next_page`. It preserves the domain, origin, revision and filters.

To consume a result in another application, use the location, table reference, SQL and typed parameters in `targets.bigquery`. The same route is available for an entry-group snapshot and a formal Google data domain. [Run the query with bq, Python or REST](skills/consume-catalog-domain/references/query-bigquery.md)

By default the reader uses the latest verified Google revision. A domain with no registered Google snapshot can return a labeled workspace result. Use `origin="google"` to require a verified cloud snapshot or `origin="workspace"` to read the editorial workspace at its current revision. A request for an unavailable cloud revision or a failed cloud verification returns an error. An empty approved page may coexist with pending proposals. Request those separately with `status="pending"`.

For a formal Google data domain, the Reader checks the metadata of a bound editorial dataset when it is absent from the project listing. A verified dataset contributes its revision to the domain history. If Google denies the read or its location or digest differs, the affected history shows partial coverage and identifies the unverified candidate revision.

A table inventory includes a fingerprint of its visible table names, types and timestamps. Its next-page call carries that fingerprint and the publication identity. If the inventory changes between pages, follow `restart_page` to open the current list from the first table in the same revision. This check uses the table listing already retrieved by the Reader.

A formal data domain can contain two completed datasets for one editorial revision, for example when one publication includes a published ontology table. An `ambiguous_publication` response identifies each dataset and its confirmation when available. Choose its `read` action or pass the displayed `expected_publication` with the same domain reference and revision to read the counts, records, graph or assets of that particular publication.

To trace a record, follow its `read_citation` call. The citation index starts at zero. A page previews up to twelve references per record and reports the full count. Pass a later index to the same call to inspect another reference. The result identifies the origin of the recorded quotation and, separately, the captured document version, locator and character position of a verified match. A record can have a source URL without a quoted passage.

Follow a Google record's `read_record` call to retrieve its definition, relationships or other stored value. A proposed deletion has `value_state="deleted"`. Older approved records with only a retained digest have `value_state="digest_only"`. For the original captured text, use the row's `read_document` call and follow its `next_page`. Each page rechecks the cited record and its approval state.

To inspect a domain's ontology in the conversation, ask “Show the pending ontology graph for `@knowledge-catalog` and select a concept to explain its relationships.” The Reader locates the topic with `kind="analysis"` and follows its `read_graph` call. The result identifies the source table, domain revision, analysis digest and editorial state. The approval label applies to the selected analysis record. A question about an individual definition uses that definition's own record and approval state.

In a published domain's card, choose **Approved ontology graphs** or **Pending ontology graphs**, then **Open ontology graph** on the analysis you want to inspect. You can open pending analyses from an empty approved view. Each choice retains the same project, region and revision.

To locate data for another application, ask “List the BigQuery tables in this domain and show which one filters by approval status.” The gcloud connection verifies the dataset and returns its current table inventory. Use `editorial_content_v1` for approval-filtered records. Open a table's `metadata_endpoint` to read its Google schema or `console_url` to inspect it in the console.

Ask “How many glossary entries and context items are pending in each domain?” to compare two revisions. Read the counts separately with each fully qualified reference. The card distinguishes approved versions, proposed changes and the inventory after acceptance. Categories count editorial records. A topic's analysis record opens the RDF graph, whose own summary counts connected concepts and witnessed relationships.

## Run the reader tests

From the repository root, run the locked suite. It also extracts the desktop extension into a path with spaces and queries the local catalog from a fresh client profile and a temporary workspace.

```sh
uv run --locked --isolated --python 3.12 --project plugins/knowledge-catalog-reader/server python -m pytest -q plugins/knowledge-catalog-reader/tests
```
