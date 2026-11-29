# Edit the Knowledge Catalog skills

Edit the `SKILL.md` in the corresponding `skills/kc-*/` folder. References, example assets, notices and helpers live beside the instructions that use them. These directories are independent working copies. The plugin reads them when preparing its MCP library. The [source manifest](skill-copies.json) records the provider, source version and original entry point SHA-256 for each copy.

| Change | Editable instructions |
| --- | --- |
| How the assistant navigates a domain or operates the catalog | [Domain workspace](skills/kc-knowledge-catalog-domains/SKILL.md) · [Curator and runtime](skills/kc-knowledge-catalog-curator/SKILL.md) |
| How to extract a source ontology, align definitions across documents or apply a reviewed vocabulary | [Ontology extraction](skills/kc-extract-ontologies/SKILL.md) · [Semantic curation](skills/kc-curate-semantic-model/SKILL.md) · [Extraction and glossaries](skills/kc-extract-with-ontology/SKILL.md) |
| How to discover Google assets and prepare a context set for one domain | [Asset discovery](skills/kc-discover-assets/SKILL.md) · [Context curation](skills/kc-curate-context/SKILL.md) |
| How to design a report, assign colors and verify the exported pages | [Diagram composition](skills/kc-diagram-composition/SKILL.md) · [Colorsets](skills/kc-colorsets/SKILL.md) · [PDF](skills/kc-pdf/SKILL.md) |
| How to deliver a requested file or use the Workspace CLI | [Google Drive](skills/kc-google-drive/SKILL.md) · [Google Workspace CLI](skills/kc-gws-shared/SKILL.md) |
| How to develop the embedded host interfaces | [Host selection](skills/kc-desktop-plugin-ui/SKILL.md) · [Claude Desktop](skills/kc-desktop-chat-plugin-ui/SKILL.md) · [ChatGPT Desktop](skills/kc-chatgpt-desktop-plugin-ui/SKILL.md) · [Codex](skills/kc-codex-plugin-ui/SKILL.md) · [Claude Code](skills/kc-code-native-plugin-ui/SKILL.md) · [OpenAI documentation](skills/kc-openai-docs/SKILL.md) |
| How to test a host, create example data or maintain a skill | [Browser tests](skills/kc-playwright/SKILL.md) · [Windows UI checks](skills/kc-computer-use/SKILL.md) · [Example data](skills/kc-generate-synthetic-data/SKILL.md) · [Skill authoring](skills/kc-skill-creator/SKILL.md) |

## Use an edit

1. Change the copy that owns the decision. For example, edit [the source ontology workflow](skills/kc-knowledge-catalog-curator/references/source-ontologies.md) to change the curation sequence. Edit [semantic curation](skills/kc-curate-semantic-model/SKILL.md) to change how the assistant decides whether two source terms are equivalent.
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
