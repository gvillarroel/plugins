# Run the local catalog skills in a domain workspace

Knowledge Catalog uses the editable plugin editions `kc-discover-assets` and
`kc-curate-context`. Their source directories are under `plugins/semantic-curation/skills/`.
Edit the entry point or a supporting reference there to change the next packaged edition.
Each fork includes its Apache-2.0 license. The runtime also preserves the original
Google Data Agent Kit 1.3.0 distribution, including all seven supporting references.
The pinned upstream commit is
`716f429da2671acbb1faaa3944948ff9e86c5cd4`. The skill files and snapshot verifier work offline after
installation. [Google's pinned skill sources](https://github.com/GoogleCloudPlatform/data-agent-kit-plugin/tree/716f429da2671acbb1faaa3944948ff9e86c5cd4/skills)

## Choose the execution path

Call `catalog_capabilities()` for the installed inventory. Each row gives the provider's release stage and a link to its documentation. A row with `mode="handoff"` can also advertise a direct read for part of that workflow. Match the name in `scan_read_tool`, `managed_read_tool` or `lineage_read_tool` to the server's `tools/list` before calling it. The `tools` and `read_api` fields can name provider operations that a separate operator performs.

For Google REST calls with a Cloud CLI login, set `KC_GOOGLE_AUTH=gcloud` on the machine that runs `catalog-domains`. The server obtains credentials from that profile and sends requests to the Google APIs. Its local MCP entry point is `python -m knowledge_catalog.domain_server stdio` in the installed runtime. The chat connection can be local or hosted. [Server setup and Google permissions](domain-hosts.md#connect-google-cloud)

| Request | Tool and scope | Result |
| --- | --- | --- |
| Browse a Google DataDomain or read an entry | Use `list_google_domains(project, location)`. For a bound editorial domain, `domain_action(action="sync")` saves the scoped search results into that workspace. Select a synchronized source for `google_mcp_entry(transport="rest")` or `domain_context`. | DataDomain hierarchy and domain-scoped entry search use Google's Preview data domains. The entry lookup reads GA entry metadata. The source context call reads Google's context for the selected asset. [Data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-use) · [Asset context](https://docs.cloud.google.com/knowledge-catalog/docs/retrieve-data-context) |
| Inspect quality or profiling | `read_google_data_scans` with the domain ID and revision of its Google snapshot, or its synchronized BigQuery source and current workspace revision. | Existing scans and their available results for that table in the selected scan collection. Starting a new scan is a separate operation. |
| Read a business glossary or a data product | `read_google_glossary` or `read_google_data_product` with the domain ID, workspace revision and source ID assigned to the exact Google resource. Use the returned UID for later pages. | Google glossary terms and categories, or the product's registered asset references. The local editorial glossary is available through `lookup_domain_glossary`. |
| Trace upstream or downstream table lineage | `read_google_lineage` checks both ends of each Google link. Start with the domain ID and revision. Include a synchronized `source_id` to trace current members of a bound domain. | Without a source ID the starting table is `editorial_content_v1`. The eligible neighbors are tables from the same verified Google publication. With a source ID, eligible neighbors are synchronized tables whose membership Google still confirms. [Data Lineage API](https://docs.cloud.google.com/knowledge-catalog/docs/reference/data-lineage/rest/v1/projects.locations/searchLinks) |
| Read a saved editorial snapshot | `read_google_domain_content` with the domain ID, published revision and approval filter. For the optional published ontology projection, use `read_google_published_ontology` with the matching receipt. | Editorial records stored in the revision's verified BigQuery table. A report with `source="google"` uses that saved revision. [Snapshot reads and writes](domain-hosts.md#save-a-domain-snapshot-to-google) |
| Review a draft or compare its concepts | `open_domain`, `review_domain_content`, `lookup_domain_glossary` and `read_domain_ontology` use the selected editor workspace. `explore_knowledge` searches its saved inventory. | Captured material and editorial decisions from the workspace's SQLite database. `publish_google_snapshot` provides the separate preview, confirmation and cloud receipt for a Google save. |

For jobs performed by another operator, call `prepare_catalog_skill(domain_id, capability_id, source_ids)` with synchronized sources from the bound domain. A response with `status="prepared"` contains checked references and instructions. Execution and its outcome belong to the indicated Google console, CLI or Toolbox.

- **Data Agent Kit and Toolbox.** Follow the generated workspace command for Discover Assets or Curate Context. Context-set publication uses the coding workspace and `kcmd`. Toolbox discovery and enrichment run in their configured toolset. Existing scans remain readable through the domain tool above.
- **Google-managed workflows.** The inventory includes Knowledge Studio, enrichment tasks, governance requests, unstructured profiling, indexed BigQuery Graph metadata and database connectors in Preview. An unstructured profile starts through Dataplex REST on a BigQuery object table. Use the provider workflow to run the task and inspect its operation. For business glossaries, products, entitlements, aspects, structured scans and dbt imports, creation, editing or access changes require the corresponding Google operator. [Google release notes](https://docs.cloud.google.com/knowledge-catalog/docs/release-notes#June_11_2026)
- **Google's remote MCP services.** The catalog, data-products and lineage MCP entries describe optional external connections. The tools above use REST with the server's Google identity by default. The catalog entry lookup and status check also accept an explicit `transport="managed_mcp"`. Inspect `endpoint` and `transport` when reporting a completed read.

## Codex and Claude Code

Use the Python interpreter in the installed curator runtime. Replace `ventas`
with a domain ID from your local registry, and supply a new destination directory.

```sh
python -m knowledge_catalog.domain_skills init ventas --home ./.kc --output ./ventas-work --host both
cd ventas-work
python -m knowledge_catalog.domain_skills verify .
python -m knowledge_catalog.domain_skills search . ingresos
```

Launch Codex or Claude Code from `ventas-work`. Codex discovers the project
skills in `.agents/skills`. Claude Code discovers them in `.claude/skills`.
`--host codex` and `--host claude` install the entry points for a single
client. Use `$discover-assets` or `$curate-context` in Codex. In Claude Code,
invoke `/discover-assets` or `/curate-context`. Both hosts read the plugin edition under
`.knowledge-catalog/skills/` through a project-specific entry point that pins the
domain and revision. The original provider files are under `.knowledge-catalog/google/`.
The
external Knowledge Catalog plugin 0.5.4 publishes MCP tools. Its generator can
produce discovery and enrichment skills from toolsets. This workspace records
discovery, enrichment and data-products in its capabilities panel.
[Google's plugin](https://github.com/GoogleCloudPlatform/knowledge-catalog-plugin/tree/0.5.4)

The snapshot contains the selected domain and its items at one revision. For a
new revision, materialize a new directory. Use `show . source ITEM_ID` to
inspect a specific saved source. Live exploration goes through the registered
domain's `sync` and `domain_context` tools. The workspace entry points carry
the full domain scope into the Google workflow, including follow-up lookups.
The hosted panel can prepare a handoff with the checked source references,
the exact domain revision, and a link to the active skill under `kc://skills/`.
Use the returned `workspace_command` to materialize that revision on the coding host.

### Mention a domain in ChatGPT

In a ChatGPT composer with plugin mentions enabled, type `@` and search for
a registered domain by title or ID. Empty input lists up to 30 domain headers.
Each suggestion includes its ID so domains with the same title are distinguishable.
Resolving a mention returns its ID and title. Use `open_domain` to explore the
selected domain. The picker sends no messages and performs no catalog writes.
[OpenAI composer mentions specification](https://github.com/openai/mcp-extensions/blob/39f91ad0bdf1435aadb879172ab2467d0e97cead/docs/spec.md#composer-at-mentions)

## Curate a context set

Open the generated `.knowledge-catalog/scope.json` in the project root.
`binding` identifies the native Google data domain. `context_set_target`
identifies a dedicated context set using the project's ID, location and an
entry-group ID derived from the domain resource. Local domains can draft
documents offline. A bound domain also has a remote target.

For a bound domain, follow the plugin's `kc-curate-context` workflow. Verify the
target's ownership, source evidence and validation plan. Google publishes the
scoped CLI as `@google-cloud/kcmd`. In the project root, the skill uses
`kcmd init --entry-group TARGET --format okf` with the exact generated target.
After initialization run the local verification command again. It checks the
generated manifest target and OKF layout. Use the skill to validate
the bundle and review the remote diff with `kcmd push --dry-run`. Publishing
requires Google credentials and the appropriate access to that context set.
[Google's curation guide](https://docs.cloud.google.com/knowledge-catalog/docs/curate-context-sets-data-agent-kit)

The offline verifier checks the original provider files, host wrappers, the
local edition digests captured for this workspace, the bound destination and
the snapshot's domain and revision. Existing workspaces retain their own pinned
instructions. Google IAM,
availability of cloud services and the remote diff are checked by the live
Google workflow. To reproduce the embedded upstream archive, run
`python scripts/bundle_catalog_skills.py` from the runtime source directory.
