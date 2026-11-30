---
name: kc-desktop-chat-plugin-ui
description: "Build or verify the Knowledge Catalog domain explorer inside Claude Desktop Chat using MCP Apps and local MCPB extensions."
---

# Knowledge Catalog Claude Desktop Chat UI

Expose inspection and navigation as tools on the active MCP App before connecting the bridge. Test a host-issued call that changes the visible section of the same card. Use scoped server reads and describe the new card when the host only supports inline results.

Open the domain card in Claude Chat and inspect **Content approval**. Select a definitions or context count to see the entries with that status. Inspect the proposed change and its cited source, then preview and confirm the selected entry. **Partially approved** means that the domain has both approved and pending context. For the reader report or the specimen review, select **Approved only** to read the approved domain or **Pending changes only** to inspect additions, modifications and deletions awaiting review. The glossary evidence ZIP includes the whole evidence archive.

Start with the pending human decision. Read
[micro-decisions.md](references/micro-decisions.md) for the default agent UI:
one bounded question, only decision-relevant evidence, and a typed result
returned to the agent. Use a full workspace only when the user requests it.

When authoring or refining presentation, follow
[craft-by-surface.md](references/craft-by-surface.md) for the actual
styling owner, supported mechanism, fallback and acceptance checks.

For graphs, charts, dense tables, or linked multi-panel interfaces, read
[rich-interfaces.md](references/rich-interfaces.md) before choosing the layout.
Apply its graph/chart recipes, host alternatives, state rules and pixel critique.

For coordinated investigations, dense matrices and reviewed actions, read
[complex-workspaces.md](references/complex-workspaces.md).

Build for ordinary Claude Desktop Chat. Identify Chat versus the Code tab
before choosing a runtime. Use [host.md](references/host.md) for transport,
packaging, current source links, and inherited evidence. Do not load a native
Claude Code Mod to supply a Chat iframe.

1. Define one complete user task and choose useful text/tools first. Add an MCP
   App when inspection or interaction benefits from UI.
2. Follow [mcp-apps.md](references/mcp-apps.md) for resources, the bridge, direct
   actions, and state. Keep host-dependent metadata in this adapter.
3. Use local stdio for local-only Desktop work. Add MCPB only when an installer
   or typed installation settings are requested. Test the extracted package.
4. Apply [interaction-quality.md](references/interaction-quality.md), including
   English copy, Nielsen H1-H10, owned palettes, and host theme boundaries.
5. Verify server, bridge, and browser behavior. Then verify actual Desktop
   resource delivery, paint, and interaction when the host is available and
   installation is authorized. Preserve unperformed checks as `untested`.

Produce runnable sources, dependency metadata, the requested package or local
configuration, exact output paths, and concise setup/test notes. Keep consent,
account policy, and remote reachability distinct from layout failures. A browser
pass alone does not establish Claude Desktop acceptance.

For sandbox integration tests, use [browser-validation.md](references/browser-validation.md).
