---
name: kc-knowledge-catalog-curator
description: "Operate the Knowledge Catalog plugin runtime and curate domain-scoped metadata, semantic evidence and Google catalog actions."
---

# Knowledge Catalog Curator

To approve an editorial baseline, first open the requested domain and read `review_domain_content`. Preview an approval against that revision and apply its proposal ID before capturing new sources. Later additions and edits need individual review. For the record selection and report options, follow the [review and export workflow](../kc-knowledge-catalog-domains/SKILL.md#review-and-export-one-domain).

Use the plugin's installed Knowledge Catalog runtime for MCP or CLI operations. The editable instructions and reference guides for this workflow are in this skill.

Use the bundled Python runtime and review interfaces to turn source
evidence into reviewable metadata. Keep actual catalog resources, synthetic
lineage, suggested concepts, and human decisions distinct.

## Establish the runtime

The executable and its locked runtime ship in the adjacent knowledge-catalog-curator skill. Resolve its path inside the installed Semantic Curation plugin. From this skill directory, the commands are:

```sh
uv run --script ../knowledge-catalog-curator/scripts/curator.py inspect
uv run --script ../knowledge-catalog-curator/scripts/curator.py install --destination ./curator-runtime --home ./.kc
uv run --script ../knowledge-catalog-curator/scripts/curator.py run --installation ./curator-runtime -- status
```

Run from the user's working directory, with the script path resolved relative
to the skill directory. Installation copies the complete runtime outside the
skill and installs its locked dependencies as a wheel. The JSON result contains
the exact interpreter, state path, and MCP configuration. Reuse that installation;
use the configured installation for later CLI calls.
For direct Python snippets, use the returned interpreter with `-I` so host
`PYTHONHOME` or `PYTHONPATH` values cannot mix another interpreter's libraries.

Read [installation.md](references/installation.md) for GitHub installation,
Claude Code/Desktop registration, engine setup, migration, and removal.

## Work in one catalog domain

Use the English domain workspace when the user needs a directory, graph, source
inventory or governance of multiple domains. Start with `list_domains`, select an
explicit ID, and keep that ID on every subsequent read and edit. Read
[the domain guide](references/domains.md) for lifecycle, Google skills and the
portable domain plugin. See [host setup](references/domain-hosts.md) for the
local Codex or Claude Code plugin and the remote ChatGPT or Claude connection.
The Google Cloud control uses gcloud or ADC on the server. Discover domains by
project and region. Read a synchronized source with `google_mcp_entry(domain_id, source_id)`.
The server checks the Google domain UID, confirms the exact entry through a domain-scoped search
and calls the Knowledge Catalog REST API. The result identifies its transport and endpoint.
Select `transport="managed_mcp"` to use Google's managed lookup explicitly. Creating a live
Google domain requires writes enabled for the selected project and region.

For a graph request, render the native card with `open_domain` or `list_domains`.
Use `compare_domains` for exact counts by category and the two explicit IDs.
For a document-backed edit, read a stored passage with `read_domain_document`.
Use `crawl_domain_documents` to acquire a new public source in the chosen domain.
Use the semantic curation and ontology extraction skills to distinguish a term
definition, a classification and an ontological relation. Preserve the source's
own wording in the supporting quote. Preview the scoped batch with
`preview_semantic_changes`; when the user requested an edit, apply that proposal
with `apply_semantic_changes`. Reopen the domain to verify its revision and
the visible evidence. The MCP prompts `compare_domain_inventories` and `improve_domain`
guide this workflow in clients that support prompts.

## Curate one decision at a time

For an ontology built from a topic's sources, follow the [source ontology and alignment workflow](references/source-ontologies.md). The extraction and curation skills guide the agent's semantic decisions. The catalog verifies the local evidence, stores the source graphs and applies the reviewed common model. Use this workflow when asked what different products share, which native concepts remain distinct, or how much of a corpus has been reviewed.

- Inspect `status`, `inventory`, `search`, or `get` for catalog questions. Remote
  reads use the configured project and location. Set `KC_GOOGLE_AUTH=gcloud` to use the active Google Cloud CLI profile for catalog, lineage, and reviewed publication operations.
- Run `analyze PATH` for supported local documents and datasets. Add the actual
  source folder to `allowed_roots` when needed. Retain provenance and limitations.
- Open `ui` for **Choose → Describe → Check quality → Plan → Decide**. Concept
  selection stages an edit; **Save draft** creates a revision. Compare real
  Open Ontologies evidence separately from explicit **Local comparison**.
- Run `lineage-demo --seed 42` for a reproducible synthetic exercise. Use
  **Choose → Explore → Check and correct → Decide → Share** to inspect dependencies,
  correct claims, review quality, and export. The demo does not establish GCP jobs.
- Read [curation.md](references/curation.md) for commands, taxonomy evidence,
  vocabulary constraints, host capabilities, and publication conditions.

Make the next useful action visible without exposing all technical details at
once. The review panels and domain workspace use English. A host's
native chrome remains controlled by that host.

## Preserve decision boundaries

Source facts and engine scores are evidence, not approval. Do not call the human
approval CLI on a user's behalf. MCP exposes comparison, review, revision, and
export tools but no approval tool. Editing invalidates existing approval.
Prepare a live plan and let the user approve the exact current revision in the
review interface before publication. Writes also require explicit project
allowlisting and enabled writes. Data Lineage access is read/export only.

Keep `.kc`, downloaded data, virtual environments, credentials, and native engine
binaries outside the skill. Do not claim successful GCP publication, Claude
authentication, or ChatGPT rendering without observing it. For detailed trust
and provenance limits, read the bundled [security boundaries](references/security.md).
