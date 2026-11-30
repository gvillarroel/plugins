# Knowledge Catalog skills and on-demand guides

The host discovers the domain commands and editorial skills under `skills/`. The MCP server publishes 12 guides that a client can read offline. The five report and delivery guides under `guides/` are available on demand with `read_catalog_skill`. The [manifest](skill-copies.json) records each guide's permanent resource ID, source attribution and exact files included in the portable library.

| Task | Editable source |
| --- | --- |
| Navigate a domain, approve content or run Curator | [Domain workspace](skills/knowledge-catalog-domains/SKILL.md) · [Curator](skills/knowledge-catalog-curator/SKILL.md) |
| Extract and compare source ontologies or apply a reviewed vocabulary | [Ontology extraction](skills/kc-extract-ontologies/SKILL.md) · [Semantic curation](skills/kc-curate-semantic-model/SKILL.md) · [Extraction and glossaries](skills/kc-extract-with-ontology/SKILL.md) |
| Discover Google assets or prepare a context set for one domain | [Asset discovery](skills/kc-discover-assets/SKILL.md) · [Context curation](skills/kc-curate-context/SKILL.md) |
| Design a domain report or verify its PDF | [Diagram composition](guides/kc-diagram-composition/SKILL.md) · [Colorsets](guides/kc-colorsets/SKILL.md) · [PDF](guides/kc-pdf/SKILL.md) |
| Deliver a requested file | [Google Drive](guides/kc-google-drive/SKILL.md) · [Workspace CLI](guides/kc-gws-shared/SKILL.md) |

The domain and Curator instructions each have one editable source. Existing MCP clients can open them at `kc://skills/kc-knowledge-catalog-domains/SKILL.md` and `kc://skills/kc-knowledge-catalog-curator/SKILL.md`. The Curator security reference in the portable library comes from its runtime's [security guide](skills/knowledge-catalog-curator/assets/runtime/SECURITY.md).

## Use an edit

1. Edit the source for the task. When adding a supporting file, include its relative path in the corresponding manifest entry under `packaging`. For example, edit [the source ontology workflow](skills/knowledge-catalog-curator/references/source-ontologies.md) to change the curation sequence. Edit [semantic curation](skills/kc-curate-semantic-model/SKILL.md) to change how the assistant decides whether two source terms are equivalent.
2. From the repository root, rebuild the portable library and check that it matches the editable directories.

   ```sh
   python plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/bundle_skill_copies.py --write
   python plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/bundle_skill_copies.py --check
   ```

3. Refresh the installed plugin from the edited checkout. With the local marketplace registered, run `codex plugin add semantic-curation@gvillarroel-plugins`. When distributing a new version, follow the [marketplace release steps](../../docs/maintenance.md#edit-or-add-a-plugin). To distribute the standalone Claude Desktop extension, rebuild its file and install the resulting package in the host.

   ```sh
   python plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py package-domain-chat --output ./knowledge-catalog-domains.mcpb
   ```

4. Verify the installed copy in a fresh session. Read the MCP resource `kc://skills/index`, then open the entry you edited, for example `kc://skills/kc-curate-semantic-model/SKILL.md`. In a tool-only host, use `read_catalog_skill`. A new Google project workspace captures its own skill files alongside the domain ID and revision.

An edit changes the guidance an assistant reads. Domain data changes through the catalog's staged workflow. The PDF exporter draws its layout in [domain_report.py](skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_report.py) and its diagrams in [domain_report_diagrams.py](skills/knowledge-catalog-curator/assets/runtime/src/knowledge_catalog/domain_report_diagrams.py). Change those files when the intended result is a different automatic rendering.
