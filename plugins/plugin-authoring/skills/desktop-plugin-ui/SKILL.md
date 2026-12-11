---
name: desktop-plugin-ui
description: Build and verify assistant plugins. Compare provider documentation, manifests, tools, UI and distribution for Anthropic, OpenAI, Google, Copilot, Pi, OpenCode and other Agent Plugins clients. Diagnose missing skills or MCP views after installation.
---

# Build plugins for the intended client

Start with [provider contracts and official references](references/providers.md).
Identify the app, version, execution location and distribution route. A model
provider alone does not determine the plugin format. For "Claude on Copilot",
use the Copilot loader. For an OpenAI-compatible model in Pi, use Pi's API.
For a single host, use its dedicated guide where available. Start each
specialist with its own `references/provider.md`.

For exact primary URLs, run `python scripts/check_sources.py --list-sources --provider openai`
from this directory. Use `--help` for provider keys. The lookup is offline.
Reopen the relevant source when a feature, release or policy may have changed.

When creating or shipping a plugin, start with the user action and the host
that must show its result. Use the [release workflow](references/release-verification.md)
for the public skill inventory, packaged MCP view, clean installation and
conversation-to-view checks. Both bundled checkers can run against another
plugin's installed directory.

For packaging, marketplace sources, or missing plugin components, compare the
[versioned loader tests](references/plugin-capabilities.md) against the
selected provider's current contract.

For UI design, start with the pending human decision. Read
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

Use this skill for cross-host choices and multi-host blueprints. For a single
known host, prefer the matching dedicated skill when available. Each dedicated
bundle is independently usable; none requires this comparison bundle.

| Target | Optional dedicated skill | Correct mechanism |
| --- | --- | --- |
| Claude Chat and Cowork | `desktop-chat-plugin-ui` | Account plugin, remote connector or separate Desktop Chat local server. Check the session before bundling local tools. |
| Claude Code terminal / Desktop Code / Claude VS Code | `code-native-plugin-ui` | Native command, Mod tree, and frontend-specific controls. |
| Pi Coding Agent | `pi-extension-ui` | TypeScript commands, native dialogs, widgets, mode-aware TUI/RPC. |
| Codex CLI / desktop / app-server | `codex-plugin-ui` | Executing-loader-specific plugins, MCP, negotiated forms, frontend rendering. |
| ChatGPT Desktop | `chatgpt-desktop-plugin-ui` | Local-thread desktop-only plugin or remote MCP Apps connection. |
| Google Cloud Gemini Enterprise | `gemini-enterprise-ui` | Separate web plugins, skills, custom MCP data stores and hosted A2UI agents. |
| Antigravity and legacy Gemini CLI | [Google](references/providers.md#google) | Pick the native manifest, migration and validation path. |
| GitHub Copilot | [Copilot](references/copilot-limits.md) | Distinguish CLI plugins and extensions, Copilot app, VS Code webviews and MCP Apps. |
| Microsoft 365 Copilot | [Microsoft](references/providers.md#microsoft) | Package actions with their declarative agent. |
| OpenCode | [OpenCode](references/opencode.md) | Match V1 or V2, server, TUI and GUI APIs and skill sources. |
| Cursor / Grok, Kiro, Perplexity and more | [Other clients](references/other-clients.md) | Check native overrides, delivery format, transports and activation. |

## Compare only the relevant surfaces

Consult [assistant-surface-matrix.md](references/assistant-surface-matrix.md) for measured UI behavior.
Use explicit product/session context; a model/provider name does not identify
the harness or renderer. Keep Desktop Chat and Code, local/remote execution,
terminal/RPC/JSON, stock host and owned frontend as separate surfaces.

When a dedicated skill is unavailable, this bundle remains self-contained:
use the matching provider section and the relevant historical host reference
from the matrix. Load only the references needed for the requested decision.

For shared architecture, read [efficient-delivery.md](references/efficient-delivery.md).
Define domain data, actions, authority, draft/commit transitions, and recovery
once. Give each requested host a short adapter record: mechanism, package,
transport, capabilities, fallback, required setup, and validation. Keep a useful
text route. Add inference, services, and frameworks only for requirements that
need them. An ordinary blueprint need not become a formal capability study.

For a plan-only request, produce the requested plan/review artifacts and check
their structure. Do not build unrequested prototypes, test projects or service
inventories merely to justify a proposed route. Name future validation as a
plan; do not report it as completed evidence. Use the compact rich-interface
reference for renderer choices and consult further host detail only when needed.

## Optional historical detail

Read only the reference needed for the comparison: [chat layouts](references/chat-patterns.md),
[bridge](references/bridge-patterns.md), [sandbox validation](references/browser-validation.md),
[current offerings](references/capability-offerings.md), [Claude Chat evidence](references/claude-chat-live.md),
[Claude native limits](references/claude-host-limits.md), [ChatGPT](references/chatgpt-limits.md),
[Codex](references/codex-limits.md), [Copilot](references/copilot-limits.md),
[distribution](references/distribution.md), [elicitation](references/host-prompts.md),
[native patterns](references/native-patterns.md), [native starter](references/native-authoring.md),
[Pi modes](references/pi-extensions.md), [Pi authority](references/pi-stateful-actions.md),
[historical authoring](references/plugin-authoring.md), [portable packages](references/portable-packaging.md),
[composition](references/ui-composition.md), [visual review](references/visual-review.md),
and [probe methodology](references/evidence-and-probing.md).

## Preserve evidence and interaction quality

Use [interaction-quality.md](references/interaction-quality.md) and
[usability-and-color.md](references/usability-and-color.md) for concrete H1-H10
checks, English authored copy, colorset1 by default, explicitly selected
colorset2, real contrast, and styling-owner boundaries. Preserve native host
themes and catalog paint; authored iframe styling remains separate.

Keep `documented`, `observed-working`, `observed-failed`, `conditional`,
`untested`, and `unsupported` scoped to the named host, build, surface, and
layer. A missing check is untested. A model response, returned HTML, valid
package, native engine, or browser fixture is not proof of signed-in host
painting. Keep inherited observations separate from the current task.

For a formal evidence study, use [report-authoring.md](references/report-authoring.md)
and the bundled typed evidence/source/report helpers. For ordinary plans, use
the requested schema directly. Do not add a second ledger merely to describe
build tests. Lead with a recommended route and its reasons; give concrete
validation actions and remaining host checks without universal support claims.
