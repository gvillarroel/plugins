# Explore Knowledge Catalog domains

Ask Claude or ChatGPT to **“Open the Knowledge Catalog domain map and compare Web Accessibility with Accessible Forms.”** Select either node to see its source, ontology, glossary and taxonomy counts. The knowledge graph connects documents to concepts. Open a concept to inspect its source passage. Text clients can request the same counts using `compare_domains`. [Host setup](domain-hosts.md)

## Work with public documents

1. Select the target domain on the map, then open **Sources → Discover documents**. Enter starting URLs and topic phrases, one per line in their respective fields. Start with the vendor's documentation index and feature guides. For example, search for `SSH`, `local model`, `cloud environment` and `self-hosted`.
2. Choose **Preview search**. Inspect the matched topics, quoted passages and source URL for each result. **Scan details** shows skipped pages, duplicate content, unvisited links and the reason the scan stopped. Expand the page budget or try a more specific starting URL when coverage is incomplete.
3. Choose the documents you need and click **Save selected documents**. The server checks each selected URL and digest against the preview and saves them together in the selected domain. In chat, use `discover_domain_documents` for the preview, followed by `capture_discovered_documents` with the selected URL and SHA-256 pairs and the same domain ID and revision.
4. Read a stored passage with `read_domain_document`. Draft the glossary definition, taxonomy classification or ontology relationship it supports. Include the source ID, locator and verbatim quotation in `preview_semantic_changes`. Inspect the affected records and inventory counts. Apply the proposal with `apply_semantic_changes` when asked to save. Reopen the record and verify its citation.

The discovery crawler follows links in public HTML and Markdown documentation. It uses the open-source lxml and markdown-it-py libraries. One scan accepts up to 12 starting URLs and 24 topic phrases. The default scan examines up to 24 pages at a depth of two and returns up to 10 ranked matches. The respective maximums are 64 pages, four links and 32 matches. The crawler checks public HTTPS destinations, approved prefixes and robots.txt. For a known public source, `crawl_domain_documents` also supports a direct capture of one to five pages.

The default approved prefix is `https://www.w3.org/WAI/`. Add collections to the selected domain with the CLI. Administrators can configure shared prefixes with the comma-separated `KC_WEB_ALLOWED_PREFIXES`. For example, these commands preview a search of two documentation collections in the Harnesses domain.

```sh
kc domains allow-web-prefix harnesses https://antigravity.google/docs/ https://learn.chatgpt.com/docs/
kc domains discover harnesses --seed https://antigravity.google/docs/features --seed https://learn.chatgpt.com/docs/codex/cli --topic "local model" --topic "remote" --max-pages 40 --max-depth 3
```

## Compare product features in one domain

To compare the meanings of terms used in separate sources, build a topic ontology with the [source ontology workflow](source-ontologies.md). It preserves the source terms, directed relations and scoped product observations alongside the decisions that build the domain vocabulary.

Open the **Harnesses** domain and select **Compare features**. Choose a feature to see each product's assessment and qualifications. **View evidence** opens the passage for that assessment.

Each assessment is a taxonomy record. Its `assessment.subject_id` identifies a product in that domain, and its `broader` relation points to the feature being assessed. Use the `Product profile` and `Comparison dimension` taxonomy subtypes for these two records. Keep one assessment per product and feature. Use `documented` for an explicit capability, `conditional` for a capability limited to a plan, client, configuration or deployment, and `unsupported` only when the cited source explicitly rules it out. An empty cell appears as **Unverified**.

For example, ask **“Compare customer-hosted model inference for Codex and Claude Code. Show the passage for each verified claim. Explain which configuration is required.”** A separate feature records provider gateways, which can route requests to managed inference. A third feature records where the agent executes commands. An SSH runner identifies the execution host and supplies no evidence on its own about where model weights run.

## Work within the selected domain

Choose the hosting Google Cloud project and region in the creation form. Each domain keeps its own destination and the directory can span projects. In a terminal, run `kc domains projects --discover`, then `kc domains create DOMAIN_ID --title TITLE --project PROJECT --location REGION`. Use `kc domains list --project PROJECT` to narrow the directory. For a domain with an existing verified Google publication, use the project and region in its receipt. Assign a destination to an unassigned legacy domain with `kc domains assign-home`.

| Task | In the embedded panel |
| --- | --- |
| Request or explore domains | Use the request action, graph or directory. Link a local record to the full Google resource for an existing project and location. The server verifies the Google identity. |
| Manage sources | In **Sources**, record the type, reference and access instructions for BigQuery, files, Google Docs, databases, skills, MCP servers, plugins, domains or other catalogs. |
| Curate knowledge | Use the ontology for classes and relationships, the glossary for definitions, the taxonomy for classification and contexts for interpretation rules. Evaluations retain checks and supporting evidence. |
| Assign operators | Record the ServiceNow portal, Jira project or GitHub workflow under **Operators** and assign it to a source in that domain. File tickets and grant IAM access in the owning system. |
| Synchronize Google records | In **Governance**, synchronize the bound domain. The server pages through Google's authorized results and retains manual entries. If an operation fails or conflicts with another edit, the prior snapshot stays available. |
| Read official metadata | On a synchronized source, request its live entry through Google's MCP server. Google IAM and indexing govern visibility. |
| Inspect or create Google domains | In **Google Cloud**, select the project and location. With writes enabled, create a domain and check its operation until Google confirms completion. |
| Review, publish and build a plugin | In **Governance**, review the current revision, save a note and publish it to the workspace. Download a plugin for that published revision for Codex or Claude Code. Later edits open a new draft. |

Record identity includes domain, kind and item ID. Two domains can use the same source name and ID while keeping distinct definitions, citations and operators. Google bindings use both full resource name and native UID. If a domain is recreated with a new UID, review its binding before reading it.

## Use stable and preview capabilities

Open **Capabilities** to see each feature's stage, runtime, mechanism and guide. Live operations include the domain directory, search using `contexts` and entry context after a fresh membership check. Data Agent Kit, MCP Toolbox and Google console workflows receive the selected domain and references. [Google data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-use) · [Data Agent Kit](https://docs.cloud.google.com/knowledge-catalog/docs/curate-context-sets-data-agent-kit)

Prepare Google's `discover-assets` and `curate-context` skills inside a dedicated domain workspace. Open the output directory in Codex or Claude Code to use that revision.

```sh
kc domains skills accesibilidad-web --output ./web-accessibility-workspace --host both
kc domains build accesibilidad-web --output web-accessibility.zip
```

The second command packages the published snapshot, both host manifests and a query skill for offline use.

## Export a domain report

Select a domain on the map, choose **Export PDF report**, then **Save file**. The opening hierarchy shows the selected domain, broad categories and example concepts. Follow a label to its definition. The taxonomy diagram uses stored classifications, and the ontology diagram uses directed source-supported relationships. Subject evidence carries text and symbols for present, conditional, absent, unknown and conflicting observations. The detailed entries preserve source and scope. You can export a draft.

To create the same report from a local terminal, specify a new output file. Supply the expected revision when you need the report to match a revision you have already reviewed.

```sh
kc domains report harnesses --expected-revision 14 --output harnesses-r14-report.pdf
```

## Prepare and restore a Google publication

Open **Governance → Prepare Google Cloud plan** or invoke `prepare_google_publication`. Inspect the domain, revision, row counts, document versions, destination and confirmation digest. The downloadable ZIP contains BigQuery data, schemas and a plan for assigning the dataset to its Google DataDomain.

```sh
kc domains export-google DOMAIN_ID --project PROJECT --location REGION --owner-name "OWNER" --output domain.zip
kc domains import-google DOMAIN_ID --project PROJECT --location REGION --owner-name "OWNER"
```

After reviewing the destination and contents, an authorized operator runs the import with `--confirm DIGEST`. Import the parent first for linked domains. The importer verifies the Google identities, data and assignment. Save the confirmed JSON result for each domain as its own receipt.

To restore to a different workspace, run `kc --home DIRECTORY domains restore-google --receipt receipt.json` with read access to the domain, its assignment and both BigQuery tables. The target ID must be available in the directory. Restore verifies the UIDs, table contents, citations and relationships before saving the revision atomically. Connect Claude or ChatGPT to that workspace to explore it.

## Store and query editorial content in Google

Choose one domain ID, one Google project and one region. A revision can be synchronized while its content is still under review. The importer preserves the editorial state and the exact value of each approved or proposed record.

| Google resource | What it contains |
| --- | --- |
| Entry group | One immutable domain revision, identified by its Google UID, domain ID, revision and snapshot labels. |
| Entry and required editorial aspect | One version per content key and approval state. The aspect stores the category, label, change, content fingerprint and value. A large value uses compression or ordered child entries under the same parent, domain and approval state. The reader verifies the parts and reassembles the full value. |
| Dedicated BigQuery dataset | The complete values, source passages and versions, evidence, ontology relationships and approval history for this revision. The receipt pins the dataset creation time, row counts and hashes. |

Use the native entry-group scope for a project without a Google Cloud organization. A project attached to an organization can also use a formal DataDomain and a DataDomainBinding. Access to the catalog and access to the data follow their respective IAM policies. Use group and dataset IAM when users need different access across domains. An approval-status filter selects records within the reader's existing permissions.

```sh
kc domains import-google DOMAIN_ID --project PROJECT --location REGION --scope-mode entry-group
kc domains import-google DOMAIN_ID --project PROJECT --location REGION --scope-mode entry-group --confirm DIGEST
kc domains read-google-content DOMAIN_ID --expected-revision N --status pending --kind context --include-values
kc domains read-google-content DOMAIN_ID --expected-revision N --status approved --kind definition
kc domains report DOMAIN_ID --expected-revision N --source google --approval-filter pending_changes --output pending.pdf
```

In Claude, ChatGPT or Codex, call `read_google_domain_content` with the same domain ID, revision and filters. Follow `next_offset` to page the result. Every cloud read reports the selected resource and revision. A pending modification keeps the previous approved value alongside the proposal. A pending deletion keeps the approved value alongside a deletion marker. An approved-only query continues to return the approved version until the decision changes.

For SQL, bind the domain ID, revision and status as parameters and use the table named in that domain's receipt.

```sql
SELECT content_key, category, label, change, value_json
FROM `PROJECT.DATASET.editorial_content_v1`
WHERE domain_id = @domain_id AND revision = @revision AND approval_status = @status
ORDER BY category, content_key
```

For ongoing synchronization, enable the worker for the selected domain and destination. A saved revision change marks that domain pending in the workspace, including while the worker is offline. Run `--once` from a scheduler or keep the process running with `--watch`. It retries incomplete uploads and records the revision whose values Google verified. A delayed upload is visible as a newer local revision when reading the previous Google snapshot.

```sh
python -m knowledge_catalog.domain_google_sync --home WORKSPACE --domain DOMAIN_ID --project PROJECT --location REGION --scope-mode entry_group --once
```
