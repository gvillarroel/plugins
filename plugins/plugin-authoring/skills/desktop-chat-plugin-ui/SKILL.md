---
name: desktop-chat-plugin-ui
description: Creates, improves, packages, and validates MCP App interfaces for ordinary Claude Desktop Chat, including local MCP servers and optional MCPB extensions. Use for interactive connectors, forms, charts, or installation diagnosis in Claude Desktop Chat; the Code tab uses a separate native runtime.
---

# Claude Desktop Plugin UI

Read [Anthropic's platform and connector guide](references/provider.md) first.
Identify ordinary Chat, unified Chat and Cowork, or the Code tab. Choose an
account plugin, a separate Desktop extension, or a remote connector according
to what the target conversation can load.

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

Use [host.md](references/host.md) for transport, Desktop installation and
inherited evidence. Keep native Claude Code Mods out of the Chat iframe.

1. Define one complete user task and choose useful text/tools first. Add an MCP
   App when inspection or interaction benefits from UI.
2. Follow [mcp-apps.md](references/mcp-apps.md) for resources, the bridge, direct
   actions, and state. Keep host-dependent metadata in this adapter.
3. Use local stdio for local-only Desktop work. For an installer or typed
   settings, package an MCPB and [test a fresh installation](references/host.md#test-a-fresh-desktop-installation).
   For remote work, check reachability, authentication and connector enablement.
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
