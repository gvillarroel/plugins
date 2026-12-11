---
name: chatgpt-desktop-plugin-ui
description: Creates, packages, and validates ChatGPT Desktop plugin interfaces using MCP Apps, desktop-only local MCP, and supported OpenAI UI extensions. Use for local-thread UI, forms, cards, file workflows, or deployment diagnosis, with separate local and remote acceptance.
---

# ChatGPT Desktop Plugin UI

Read [OpenAI capabilities and sources](references/provider.md) first. Select
the installation route and target thread, then check the relevant UI and
distribution requirements against the actual build.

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

Identify a local Desktop thread versus a remote connection, the actual build,
and account/workspace controls. Read [host.md](references/host.md). Keep Codex,
ChatGPT web/mobile, and Desktop rendering claims scoped to their actual host.

1. Start with useful tools and a standard MCP App when the workflow needs UI.
   Use [mcp-apps.md](references/mcp-apps.md) for resource metadata, the bridge,
   direct actions, state, and browser checks.
2. Use [portable-packaging.md](references/portable-packaging.md) for a local
   package and fresh extracted-runtime verification. A desktop-only local
   stdio route and a remote HTTPS/tunnel connection have different gates.
3. Check the OpenAI MCP Extensions specification for additional surfaces.
   Feature-detect legacy `window.openai` methods only for remaining gaps.
   Keep a usable standard or text route when an extension is absent.
4. Apply [interaction-quality.md](references/interaction-quality.md), preserving
   native permissions, host theme, authored English copy, and owned palettes.
5. For local Work, follow the [first-install and chat checks](references/host.md#first-install-in-work).
   Open the released plugin in a fresh conversation. Send a request from chat
   and verify that the mounted view changes within the selected scope. Record
   the Desktop build, launch location and visible outcome for each check.

Deliver executable sources, requested package or connection configuration,
exact output paths, test commands, and remaining host checks. Keep public
submission eligibility separate from local authoring. A setup screen or browser
fixture alone does not establish live ChatGPT component acceptance.

For sandbox integration tests, use [browser-validation.md](references/browser-validation.md).
