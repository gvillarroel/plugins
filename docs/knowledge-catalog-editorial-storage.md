# Editorial storage in Google Knowledge Catalog

The Semantic Curation plugin saves approved values and pending proposals in Google Knowledge Catalog. Operators can read a particular domain at a particular revision, trace a definition or relationship to its source, and export either the approved edition or the changes awaiting review. The storage format was introduced in plugin 1.36.2. Starting with 1.37.0, each newly registered domain has a hosting Google Cloud project and location. [Original storage implementation](https://github.com/gvillarroel/plugins/commit/9403a6b09242129dd9e66b36899241630d8d9cff)

## Choose where a domain lives

New publications record their completion after their Google tables and catalog entries have been verified. Older publications retain their original protocol. [Publication completion and Reader discovery](knowledge-catalog-publication-completion.md)

Choose a Google Cloud project and location when requesting a domain in the embedded workspace. Different domains in the same directory can live in different projects. The selected destination is stored with the domain and used to build its Google publication plan. Changing the workspace default leaves existing destinations intact. Each domain ID identifies one domain throughout the directory.

```sh
kc domains projects --discover
kc domains create research --title "Research" --project research-catalog --location us-central1
kc domains create operations --title "Operations" --project operations-catalog --location europe-west1
kc domains list --project operations-catalog
```

Project discovery uses the caller's credentials. To enable cloud writes for the two example destinations, an operator with appropriate Google IAM access configures the workspace. Supply every project that should remain on the write allowlist when using `--allow-project`. Repeating `--project-location` for a project sets its allowed regions. Projects with no regional override use the configured default location.

```sh
kc configure --project research-catalog --location us-central1 \
  --allow-project research-catalog --allow-project operations-catalog \
  --project-location operations-catalog=europe-west1 --enable-writes
```

A saved editorial request appears in the directory immediately. A successful Google publication produces a receipt for the selected project and location. Older domains with an established Google destination retain it. Use `kc domains assign-home` to select a destination for an existing local domain that has none.

## Storage model

An **editorial domain** is a named collection of sources, concepts, relationships and review decisions. A **snapshot** captures its saved state at a numbered revision. In entry-group mode the plugin creates one custom Google entry group and one BigQuery dataset for that domain revision. The entry group carries the domain ID, revision and snapshot fingerprint as labels. Google assigns its UID. This mode worked in a project without a Google Cloud organization. Projects using formal Google data domains can use the plugin's DataDomain and DataDomainBinding mode. [Google entry groups](https://docs.cloud.google.com/knowledge-catalog/docs/ingest-custom-sources) · [Google data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-use)

| Object | What an operator can recover |
| --- | --- |
| Editorial entry | One content key in one approval state. The complete identity is the domain ID, revision, content key and approval state. |
| Required editorial aspect | The category, label, change, content fingerprint and value. A large value uses compressed JSON or ordered child entries under the same parent. The reader checks the fragment hashes and reassembles the original value. |
| BigQuery dataset | Full editorial values in `editorial_content_v1`, decision history in `editorial_history_v1`, and the source passages, document versions, ontology data and supporting evidence included in the snapshot. |
| Publication receipt | The entry group name and UID, dataset identity and creation time, table row counts and hashes, and the verified index of native entries. The importer records completion after verifying the uploaded snapshot. |

The plugin uses the same regional entry type and aspect type for multiple groups. They describe the common schema. The entries, evidence and decisions belong to their respective domain snapshots. [Native entry implementation](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_entries.py) · [Publication and receipt](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_group.py)

## Approval and provenance

| Editorial event | What an approved query returns | What a pending query returns |
| --- | --- | --- |
| Add a new definition | No version for that key | The proposed definition, marked `added` |
| Edit an approved definition | The last approved definition | The proposed replacement, marked `modified` |
| Propose deletion of an approved definition | The last approved definition | A `deleted` marker with an empty proposed value |
| Approve the current value | The approved value and its approval revision | No pending version for that key |

Synchronization preserves human review decisions. A domain can be in draft and already have a verified Google snapshot. An operator checking a citation follows the saved source URL, document version and passage locator. An operator checking the origin of a report follows the Google receipt and the editorial table identified in the PDF metadata. [Editorial schema and validation](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_editorial.py)

## Publish, query and report

Set `WORKSPACE`, `DOMAIN`, `PROJECT` and `REGION` to the intended destination. Use the installed runtime and credentials with access to both Knowledge Catalog and BigQuery. The project's regional write settings must allow publication.

1. Preview the import and inspect its target, revision, row counts and confirmation digest.
2. Apply that digest to the same destination. Save the returned receipt as `receipt.json` for recovery.
3. Set `REVISION` to the verified revision. Query either approval state and select a category as needed.

```sh
kc --home "$WORKSPACE" domains import-google "$DOMAIN" --project "$PROJECT" --location "$REGION" --scope-mode entry-group
kc --home "$WORKSPACE" domains import-google "$DOMAIN" --project "$PROJECT" --location "$REGION" --scope-mode entry-group --confirm "$DIGEST" > receipt.json
kc --home "$WORKSPACE" domains read-google-content "$DOMAIN" --expected-revision "$REVISION" --status pending --kind context --include-values
kc --home "$WORKSPACE" domains report "$DOMAIN" --expected-revision "$REVISION" --source google --approval-filter approved --output approved.pdf
kc --home "$WORKSPACE" domains report "$DOMAIN" --expected-revision "$REVISION" --source google --approval-filter pending_changes --output changes.pdf
kc --home "$WORKSPACE" domains report "$DOMAIN" --expected-revision "$REVISION" --source google --approval-filter all --output proposed-domain.pdf
```

The **approved** edition shows the effective baseline. **Pending changes** shows the affected context, additions, edits and proposed removals. The hierarchy diagram shows both parents when a pending change moves a classification. **Full domain with pending changes** shows how the domain would read if the proposed changes were accepted. Proposed removals disappear from that projection. Each edition starts with domain context and states the number of pending definitions on every page. For scripts using Curator runtime 0.51 or later, select `pending_changes` for the delta and `all` for the consolidated draft.

### Explore a publication from chat

Open **Use in Reader** in the Curator card for the selected domain. The generated read request includes the origin, domain identity and revision. A Google reference includes its project and location. A workspace-only reference opens the named local workspace. When a Google revision has more than one physical publication, select the required dataset and reuse the returned snapshot reference for later reads.

The Reader map connects a project to the domains it hosts. Select two domains or revisions to compare their inventories. Each nonzero approval count opens the records for that column, category and state. **Taxonomy records** contains the classifications and their recorded broader links. **Topic groups** counts the groups used to organize an ontology analysis. **Topic concepts** and **Topic relations** count nodes and directed assertions in the topic model. The complete graph opens from the corresponding analysis record.

### Export from a fresh profile

Curator runtime 0.52 supports a Google PDF or RDF export from a machine with an authenticated `gcloud`, the required read permissions and the publication receipt. Call `export_domain_report` or `export_domain_ontology` with `source="google"`, the domain ID, expected revision and receipt. Set `portable_scope` to the intended project, location, scope UID and confirmation. For an entry-group publication the scope UID is `entry_group_uid`; for a formal data domain it is `uid`. The export verifies the selected Google resources and reconstructs the snapshot in a temporary database. It leaves the editorial profile as it found it.

Inspect `google_snapshot.confirmation_evidence` to see how the confirmation was established. A v1 publication can provide a verified Google completion marker. For legacy publications the supplied receipt provides the confirmation, and the export verifies resource ownership, row counts and data hashes against Google. The returned `artifact_sha256` identifies the downloaded PDF or ZIP. The ledger digest identifies the published editorial rows.

In a connected chat, ask “Read the pending context items in the Knowledge Catalog domain at revision N from Google, and include their source passages.” The corresponding MCP tool is `read_google_domain_content`. Supply the exact domain ID, the verified revision and `include_values=true`. Follow `next_offset` to retrieve subsequent pages. The response identifies the remote revision and flags a newer local revision when one exists. [CLI and MCP query behavior](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_query.py)

For a direct SQL inspection, take the table identifier from the selected receipt. Bind `@domain_id` and `@status` as STRING parameters and `@revision` as INT64.

```sql
SELECT content_key, category, label, change, value_json
FROM `PROJECT.DATASET.editorial_content_v1`
WHERE domain_id = @domain_id
  AND revision = @revision
  AND approval_status = @status
ORDER BY category, content_key
```

## Isolation, synchronization and recovery

**Access.** The plugin checks the selected domain, group UID, dataset identity and content hashes against the receipt. IAM determines who can read the group and its dataset, including access inherited from the project. Grant each audience the necessary catalog and BigQuery permissions. A reader with access to a whole snapshot can query both approval states. [Knowledge Catalog IAM](https://docs.cloud.google.com/knowledge-catalog/docs/iam-and-access-control) · [BigQuery dataset access](https://docs.cloud.google.com/bigquery/docs/control-access-to-resources-iam)

**Synchronization.** Enable the worker for each domain and destination that should follow saved edits. The workspace stores the requested and completed revisions in a checkpoint. A scheduled `--once` invocation or a running `--watch` process uploads the newest saved state and retries interrupted uploads. Several edits between runs can produce a single snapshot of the latest revision. Approval history travels with it. A stopped worker resumes from its durable checkpoint when it next runs. [Synchronization worker](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_sync.py)

**Recovery.** Use a fresh workspace where the domain ID is available and the saved receipt for the desired revision. Restore checks resource identities, row digests and source evidence before committing the local domain. Run a pinned cloud read after restore to verify the native entry index as well. [Restore implementation](https://github.com/gvillarroel/plugins/blob/9403a6b09242129dd9e66b36899241630d8d9cff/plugins/semantic-curation/skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_google_restore.py)

```sh
python -m knowledge_catalog.domain_google_sync --home "$WORKSPACE" --domain "$DOMAIN" --project "$PROJECT" --location "$REGION" --scope-mode entry_group --once
kc --home "$NEW_WORKSPACE" domains restore-google --receipt receipt.json
kc --home "$NEW_WORKSPACE" domains read-google-content "$DOMAIN" --expected-revision "$REVISION" --status pending --limit 1
```

## Verified deployment example

The arXiv study `agent-harness-knowledge-management` provided a live check at revision 7. The native catalog returned 204 editorial versions. BigQuery returned the same values and the same state counts. All 204 awaited review, including 140 definitions and 12 context records. Those figures describe that study at that revision. The Knowledge Catalog domain documenting this solution has its own sources, identity and review counts.
