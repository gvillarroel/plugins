# Open Knowledge Catalog Domains inside Claude or ChatGPT

For another computer, use the [desktop installers and first-run guide](https://github.com/gvillarroel/plugins/blob/main/docs/knowledge-catalog-desktop.md). The Reader opens Google publications. The Domains extension starts an editorial workspace on the machine running its server.

Enable the connector or mention the plugin and ask **“Open my Knowledge Catalog domain map.”** The `list_domains` tool opens the interactive workspace in the conversation. Use `open_domain` for a specific ID or `compare_domains` to open two linked domains side by side. The selector, graph, record inspector and publication controls use the same connection and keep the target domain explicit.

| Application | Connection | Storage and identity |
| --- | --- | --- |
| Claude Desktop Chat | Local MCPB extension or local server named `catalog-domains` | Local SQLite and the user's Google Cloud CLI session or application default credentials (ADC). |
| ChatGPT Desktop Work or Codex local thread | The `semantic-curation` marketplace plugin with MCP stdio | Can share Claude Desktop's exact `KC_HOME`. |
| Claude or ChatGPT remote connector | HTTPS MCP endpoint with OAuth | Persistent SQLite and the deployment's configured gcloud or ADC identity. Each instance has its own operator. |
| Claude Code or Codex CLI | Local marketplace package | The same scoped tools with structured text results. |

## Connect Google Cloud

Run `gcloud auth login` on the machine running the plugin. In the chat card, open **Google Cloud** and select the project and location. Bind a domain, synchronize it under **Governance**, then select **Sources → Read Google entry** on a synchronized source. The server reads current entry metadata from the Google REST API. [Google data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-manage) · [Get an entry](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.entryGroups.entries/get)

To set the project's defaults in this workspace, run the following command using the installed runtime. If the installation uses a custom `KC_HOME`, pass that directory.

```powershell
kc --home "$env:USERPROFILE/.knowledge-catalog-curator" configure --project PROJECT --location REGION
```

Local and hosted servers support `KC_GOOGLE_AUTH=gcloud`, `adc` or `auto`. Automatic mode uses ADC specified by `GOOGLE_APPLICATION_CREDENTIALS`, an available gcloud SDK session or environment ADC. Set `KC_GCLOUD_PATH` if the desktop needs an absolute path and `GOOGLE_CLOUD_QUOTA_PROJECT` for a different quota project. Set `KC_GOOGLE_AUTH=gcloud` for a deployment with a dedicated Google Cloud CLI profile, or `adc` for a workload identity. Google credentials stay on the server.

The server verifies the bound DataDomain UID and searches with that DataDomain as the exact `contexts` filter. It calls `entries.get` only for a returned member, using the project and location of that entry. The status indicator checks the public REST discovery document. A successful domain or entry read verifies Google IAM access for that operation. To select Google's managed endpoint, pass `transport="managed_mcp"` to `google_mcp_entry` or `google_mcp_status`. Each result identifies the endpoint used. [Search entries](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations/searchEntries) · [Managed remote MCP](https://docs.cloud.google.com/knowledge-catalog/docs/use-remote-mcp)

Use `read_google_data_scans(domain_id, expected_revision)` to list existing quality, profiling and documentation scans for the verified editorial table of a Google publication. For a synchronized BigQuery table, include its `source_id` and the current workspace revision. The default scan collection is the table's project and location. Supply `scan_project` or `scan_location` when a different collection owns the scan. Continue with `next_page_token` or pass a returned `scan_id` for the latest quality score, pass status or profile row count when Google has published one. An empty list describes only that table and collection. Listing requires `dataplex.datascans.list`. Detailed results require `dataplex.datascans.get` and `dataplex.datascans.getData`. [List scans](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataScans/list) · [Get a scan](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataScans/get)

Call `read_google_lineage(domain_id, expected_revision, direction="upstream")` to trace the verified publication’s `editorial_content_v1` table to other tables recorded in that snapshot. Use `direction="downstream"` for consumers. To trace a synchronized BigQuery table, include its `source_id` and current workspace revision. Both endpoints must be synchronized members that Google still assigns to the selected domain.

The response shows live Google Data Lineage observations. The revision identifies the domain selection and makes no claim about the date or approval of an event. `omitted_links` counts withheld links on this page. Follow `next_page_token` with identical arguments, even on a page with zero visible links. Start from the first page if the server has restarted or the cursor has expired. Google requires `datalineage.locations.searchLinks` on the request parent and `datalineage.events.get` in projects holding the events. A `SERVICE_DISABLED` error means the service could not answer. [Google Data Lineage link search](https://docs.cloud.google.com/knowledge-catalog/docs/reference/data-lineage/rest/v1/projects.locations/searchLinks)

For a live Google glossary, choose a domain source whose reference identifies the glossary itself, such as `//dataplex.googleapis.com/projects/PROJECT/locations/REGION/glossaries/GLOSSARY`. Call `read_google_glossary` with its `domain_id`, `source_id` and workspace `expected_revision`. Select `view="terms"` or `view="categories"` and optionally supply an `item_id`. The response identifies a `google_managed_glossary`. To examine locally reviewed definitions, call `lookup_domain_glossary`. For a source linked to `projects/PROJECT/locations/REGION/dataProducts/PRODUCT`, call `read_google_data_product` with `view="assets"` to see its registered resource links. Reuse each parent's `resource.uid` as `expected_uid` with `next_page_token`. These are live Google reads at a pinned workspace assignment. [Google glossaries](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.glossaries) · [Google data products](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataProducts)

To authorize real domain creation, an administrator uses `kc --home DIRECTORY configure --project PROJECT --location REGION --allow-project PROJECT --enable-writes`. The Google identity needs `dataplex.dataDomains.create`. Review the target project, location, domain ID and owner contact before submitting **Create domain in Google Cloud**. Check the operation from the directory, including after reopening the card. A workspace domain request creates a local editorial record. [Google DataDomain creation](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains/create)

## Save a domain snapshot to Google

Open a domain in the chat card and choose **Save to Google**. A domain linked to a formal Google DataDomain uses its verified binding and UID, even when its editorial ID differs from the Google resource ID. An unbound domain uses a revision-specific entry group in its registered project and region. Each snapshot keeps the approval state of every editorial version.

The **Storage** panel shows the current workspace revision and the latest Google save recorded for this domain, project and region. **Verify in Google** rereads the pinned snapshot and checks the editorial table against the receipt. If the workspace has advanced, the report source defaults to the local revision and you can select the saved Google revision. The **Content approval** panel counts approved and pending definitions and context in the workspace. In **Review content**, filter by title or record identifier before paging through matches. The domain totals stay visible in the panel when you return.

Use **Storage → Use in Reader** to copy a domain URI or the complete `get_domain_consumption` tool call. The Curator exposes `get_domain_reader_references(domain_id, expected_revision)` through its domain MCP. A saved publication carries the Google project, location, editorial ID and exact revision. In a host that supports chat messages, **Ask in chat** passes the dataset and writer confirmation to help select the right physical publication. The Reader provides its own publication fingerprint. A registered data domain uses its separate `/dataDomains/` resource and UID to read native bindings. An editorial workspace uses `kc-domain://catalog/ID` with `origin="workspace"` and requires the Reader to use the same backend. The approval filter begins at **Approved only** when a source is selected.

For PDF export, choose **Approved only** for accepted material, **Pending changes only** for the affected entries and their proposed changes, or **Full domain including pending** for the current whole-domain draft. The download dialog identifies the selected revision and its report source for every edition and glossary archive. A local export is labeled **Editorial workspace** even if that workspace was originally restored from Google. Saved historical attachments without source metadata are labeled **Source not recorded in this attachment**.

After a publication is interrupted, **Check interrupted publication** appears for verifiable attempts. Match the revision, hosting project and dataset, then choose **Check final marker**. The MCP tool `list_google_publication_recoveries` lists local candidates and `recover_google_publication` checks the exact Google marker before recording its receipt locally. A missing marker leaves the attempt pending. A permission error identifies the failed check. Content approval is independent of receipt recovery.

In **Source ontologies**, choose the workspace or last recorded Google revision under **Ontology archive source**. Both archive buttons use this selection. The download names the topic analysis revision and its origin. The full-source option also includes the exact document versions used in that analysis.

1. Choose **Include published ontology table** to add the published classes, relationships and omissions. The default snapshot omits this optional table. **Index editorial records as native Google entries** is optional for a DataDomain and included for an entry group.
2. Choose **Preview snapshot**. The offline preview shows the destination resource, editorial row count, ontology table and indexing options. It checks completed receipts in this workspace. Each native index belongs to one domain and revision. An existing index with a different snapshot requires the original options or a new editorial revision.
3. Choose **Save snapshot** to confirm this exact plan. The server checks the Google identity, resources and write authorization before reporting the receipt. Repeating the same confirmation returns the saved receipt. A different domain, revision, destination or set of effective options requires its own preview.

New snapshot datasets and native editorial entry groups carry the Google label `kc_completion=v1`. After verifying the editorial tables and requested catalog entries, the writer creates the empty BigQuery table `publication_receipt_v1`. Its metadata identifies the completed publication. The Reader uses this marker to distinguish a saved revision from an upload still in progress. Previously completed snapshots remain readable under the legacy protocol.

A chat agent can call `publish_google_snapshot` with `domain_id`, `expected_revision` and the optional booleans `include_published_projection` and `native_entries`. Supply `project` and `location` to check the registered home. Repeat the same arguments and add the returned `confirmation` to apply. For a downloadable plan, call `prepare_google_publication` with those options and the preview’s `scope_mode`. The CLI equivalents are `kc domains export-google` and `kc domains import-google` with `--scope-mode data-domain` or `--scope-mode entry-group`, plus `--include-published-projection` and `--native-entries` when selected.

## Claude Desktop Chat

From the repository root, with `uv` installed, register the server. The installer preserves other local connectors. Pass `--home DIRECTORY` to select a custom catalog.

```powershell
uv run --script plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py register-domain-chat
```

After Claude loads the configuration, open a chat, enable `catalog-domains` and ask **“Compare Web Accessibility and Accessible Forms on the domain map.”** The controls appear in the response card. Expand the card if the host offers fullscreen mode.

To install on another machine, build the MCPB extension with its packaged source and locked uv dependencies.

```powershell
uv run --script plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py package-domain-chat --output ./knowledge-catalog-domains.mcpb
```

Open the file in Claude Desktop. Use one installation method per profile so the connector appears once. Local extensions are subject to organization settings. [Claude Desktop extensions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Claude MCP Apps](https://claude.com/docs/connectors/building/mcp-apps/getting-started)

## ChatGPT Desktop Work and Codex

Register the marketplace from the repository root, then install the plugin. The initial uv invocation may download Python 3.12 and the locked dependencies.

```powershell
$repo = (Resolve-Path .).Path
codex plugin marketplace add "$repo"
codex plugin add semantic-curation@gvillarroel-plugins
```

Open **Work** or **Codex** in ChatGPT Desktop and choose a local thread. Enable **Semantic Curation** under **Plugins**, mention it in the composer and ask **“Open my Knowledge Catalog domains.”** This path uses the same runtime as Codex. Reopen the app if the plugin directory needs refreshing. [Local marketplaces](https://developers.openai.com/plugins/build/plugins#build-your-own-curated-plugin-list) · [Desktop plugins](https://developers.openai.com/plugins/deploy/desktop-only)

Compatible hosts can surface **Knowledge Catalog Domains** in a global sidebar or thread panel. Claude supports Artifacts entry points and pinning for eligible remote connectors and organizations. Hosts that negotiate context updates can pass the selected domain back to the conversation. [Claude entry points](https://claude.com/docs/connectors/building/mcp-apps/entry-points) · [ChatGPT extensions](https://developers.openai.com/plugins/build/extensions)

A new catalog starts empty. Both desktop hosts default to `.knowledge-catalog-curator` under the user's profile. To share a custom catalog, launch both connectors with the same absolute `KC_HOME`.

## Export from a portable Google receipt

In a new profile, give the connector the full JSON publication receipt returned by the domain's publisher.
Select `export_domain_report` for a PDF or glossary archive. Select `export_domain_ontology` and its
`topic_id` for the RDF and source ontologies. For either tool, pass `source="google"`, the receipt,
`domain_id`, `expected_revision`, and a `portable_scope` containing four values from the selected publication.

| Portable scope field | Receipt value |
| --- | --- |
| `project`, `location` | The domain's hosting Google project and location |
| `scope_uid` | `entry_group_uid` for an entry group, or `uid` for a formal DataDomain |
| `confirmation` | The full 64-character publication confirmation |

The connector needs permission to read the selected project with Resource Manager `projects.get`.
It uses its Google identity to verify the native scope, dataset, table schemas, row digests
and editorial history in a temporary catalog. It also checks the native index when included. The
active workspace can contain a domain with the same name in another project. With a portable scope,
the result's `local_revision` is null because the export reads only Google. For the current publication
protocol, Google verifies the confirmation against its completion marker. For older publications,
`confirmation_evidence="legacy_receipt_only"` identifies the digest supplied by the publisher's receipt.
Verify the downloaded PDF or ZIP against the result's `size_bytes` and `artifact_sha256`.

To retain a local copy in a new directory, use
`kc --home /path/to/fresh-profile domains restore-google --receipt /path/to/receipt.json`.

## Remote connectors for ChatGPT and Claude

Configure your OAuth provider for an authorization-code client with PKCE, the connector redirect URIs and the `catalog.workspace` scope. The issuer must publish authorization metadata and HTTPS JWKS and issue RS256 access tokens with `iss`, `sub`, `exp`, `aud`, `scope` and either `client_id` or `azp`. The audience must match the public `/mcp` URL exactly. [ChatGPT authentication](https://developers.openai.com/plugins/build/auth) · [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)

On the server, extract the released `knowledge-catalog-domains.mcpb` as a ZIP and enter the extracted directory containing `pyproject.toml` and `uv.lock`. The same command works from `plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime` in a checkout. Install `uv` and configure the service operator's Google identity there. The chat clients on the other machines only need the authorized connector. Replace the following example values with that deployment's values.

```sh
export KC_HOME=/srv/knowledge-catalog/operator
export KC_OAUTH_ISSUER=https://id.example.org/
export KC_OAUTH_JWKS_URL=https://id.example.org/.well-known/jwks.json
export KC_OAUTH_RESOURCE=https://catalog.example.org/mcp
export KC_OAUTH_SUBJECT=operator-sub-from-your-issuer
uv run --locked --no-dev --python 3.12 --project . python -I -m knowledge_catalog.domain_server cloud --host 127.0.0.1 --port 8000
```

Provide persistent storage for SQLite. Terminate HTTPS at a proxy that preserves the Host header and serves both `/mcp` and `/.well-known/oauth-protected-resource/mcp`. Configure a separate directory and authorized subject for each operator. Google reads and reviewed publications use the instance's configured identity and Google IAM. The connector's OAuth token authenticates its operator to this plugin.

Create a custom connector using that HTTPS `/mcp` endpoint in Claude or ChatGPT. Choose OAuth, link the account and invoke `list_domains` in a chat with the connector enabled. Hosts with MCP Apps support render the widget in the chat. Editorial publication belongs to the selected instance. Connect multiple clients to the same endpoint and authorized operator to share a remote catalog. [Connect ChatGPT](https://developers.openai.com/plugins/deploy/connect-chatgpt) · [MCP Apps](https://modelcontextprotocol.io/docs/extensions/apps)

To diagnose a connection from another network, download [check_catalog_connector.py](https://github.com/gvillarroel/plugins/blob/main/tools/check_catalog_connector.py) and run `uv run --script check_catalog_connector.py https://catalog.example.org/mcp` with your actual URL. This checks TLS, routing and OAuth discovery. For a signed-in delivery check, supply a connector access token issued for that exact URL in the environment variable `KC_CONNECTOR_ACCESS_TOKEN` and add `--authenticated`. It retrieves the directory tool's UI resource and reports its HTML fingerprint. Open the map inside the chat to verify rendering in that client.

Native MCP Apps render verified portable PDFs and ontology or glossary ZIPs directly from the Google result. The card matches the original export arguments, project, region, scope UID, publication confirmation and editorial ledger digest. It verifies the file size and SHA-256 before enabling download. If the host supplied metadata alone, choose **Prepare verified download** to regenerate the same edition from its receipt. This workflow leaves the current workspace selection and domain registrations intact.
