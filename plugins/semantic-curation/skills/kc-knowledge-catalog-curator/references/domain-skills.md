# Run the local catalog skills in a domain workspace

Knowledge Catalog uses the editable plugin editions `kc-discover-assets` and
`kc-curate-context`. Their source directories are under `plugins/semantic-curation/skills/`.
Edit the entry point or a supporting reference there to change the next packaged edition.
Each fork includes its Apache-2.0 license. The runtime also preserves the original
Google Data Agent Kit 1.3.0 distribution, including all seven supporting references.
The pinned upstream commit is
`716f429da2671acbb1faaa3944948ff9e86c5cd4`. The package works offline after
installation. [Google's pinned skill sources](https://github.com/GoogleCloudPlatform/data-agent-kit-plugin/tree/716f429da2671acbb1faaa3944948ff9e86c5cd4/skills)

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
