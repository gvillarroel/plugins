# Choose the plugin contract

Reviewed 2026-12-11. Start with the app that loads the files, the user action
and the delivery channel. The model name alone cannot select a plugin format.
Read the matching section and the official page for the feature in question.
Recheck the page and target build before publishing. Record a versioned test
separately if it disagrees with the current documentation.

[Anthropic](#anthropic) · [OpenAI](#openai) · [Google](#google) ·
[GitHub](#github) · [Microsoft](#microsoft) · [Pi](#pi) ·
[OpenCode](#opencode) · [Standards](#standards) ·
[Other clients including Cursor, Kiro and Perplexity](other-clients.md)

## Anthropic

Start with [support by platform](https://claude.com/docs/plugins/platform-support)
and [structure and testing](https://claude.com/docs/plugins/build). Keep
`.claude-plugin/plugin.json` separate from component directories at the root.

| Target | What to ship and check |
| --- | --- |
| Claude Chat | Use skills or Markdown commands and fixed remote connectors. Verify the user can connect each service. Ordinary Chat ignores bundled local servers. Hooks and agents require the unified experience, Cowork or Code. |
| Cowork | Test the session location before using bundled local servers. These run on the user's computer in local sessions. A top-level `bin/` blocks installation in Chat and Cowork. |
| Desktop Chat with local tools | Configure stdio separately or ship a [desktop extension](https://claude.com/docs/connectors/building/mcpb). Validate the MCPB [manifest](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md) with the [CLI](https://github.com/modelcontextprotocol/mcpb/blob/main/CLI.md). Verify a [tool-launched UI](https://claude.com/docs/connectors/building/mcp-apps/getting-started) from a fresh desktop session. |
| Hosted connector | Follow [connector setup](https://claude.com/docs/connectors/building) and [testing](https://claude.com/docs/connectors/building/testing). Check remote reachability and authorization. For [app tools](https://claude.com/docs/connectors/building/mcp-apps/app-tools) and [entry points](https://claude.com/docs/connectors/building/mcp-apps/entry-points), verify remote transport, unified experience and organization access. |
| Claude Code | Use the [manifest](https://code.claude.com/docs/en/plugins/manifest-reference) and [component locations](https://code.claude.com/docs/en/plugins/components). For native UI, select a [supported Mods frontend](https://code.claude.com/docs/en/plugins/mods/overview), check the [element matrix](https://code.claude.com/docs/en/plugins/mods/reference) and [test the drawing](https://code.claude.com/docs/en/plugins/mods/test). Test each target frontend separately. |

For Chat UI, use the [quickstart](https://claude.com/docs/connectors/building/mcp-apps/quickstart),
[design guide](https://claude.com/docs/connectors/building/mcp-apps/design-guidelines)
and [display modes](https://claude.com/docs/connectors/building/mcp-apps/display-modes).
Keep an inline fallback. For a blank result check [bridge and rendering failures](https://claude.com/docs/connectors/building/mcp-apps/troubleshooting).

For Code, verify [installation scope](https://code.claude.com/docs/en/plugins/install)
and [CLI validation](https://code.claude.com/docs/en/plugins/cli-reference).
Use [Mod setup](https://code.claude.com/docs/en/plugins/mods/create),
[version requirements](https://code.claude.com/docs/en/plugins/mods/overview#where-mods-run)
and [drawing APIs](https://code.claude.com/docs/en/plugins/mods/interface)
for the target build.

For a developer-owned application, the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/plugins)
loads local paths with `type: "local"`. For the Messages API use
[tool definitions](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview)
or the [MCP connector](https://platform.claude.com/docs/en/agents-and-tools/mcp-connector).
The application owns the UI.

## OpenAI

Check [availability by client](https://learn.chatgpt.com/docs/plugins).
Start with [skills](https://developers.openai.com/plugins/build/skills)
for instructions, an [MCP server](https://developers.openai.com/plugins/build/mcp-server)
for live actions and the [package contract](https://developers.openai.com/plugins/build/plugins)
for distribution. Use root `plugin.json`, `skills/` and optional `mcp.json`.
An inline `extensions.com.openai` object replaces the entire legacy
`.codex-plugin/plugin.json` overlay. Check the effective installed copy.

| Target | What to ship and check |
| --- | --- |
| ChatGPT Desktop, local threads | Follow [desktop-only packaging](https://developers.openai.com/plugins/deploy/desktop-only). Use stdio for a local server or `requires_local_executor` for a skills-only package that needs local execution. Partner eligibility for public local MCP submission is separate from local testing. |
| Hosted ChatGPT | Follow [connection and refresh](https://developers.openai.com/plugins/deploy/connect-chatgpt), [authentication](https://developers.openai.com/plugins/build/auth) and, for private networks, [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Test missing consent and insufficient scopes. [Public submission](https://developers.openai.com/plugins/deploy/submission) requires public HTTPS for remote servers and excludes hooks and `.app.json` references. |
| ChatGPT or Codex UI | Implement [MCP Apps](https://developers.openai.com/plugins/build/chatgpt-ui) first. Negotiate [extensions](https://developers.openai.com/plugins/build/extensions) using the [wire contract](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md). Check [origin migration](https://developers.openai.com/plugins/guides/widget-origin-migration) per registration and [host-specific APIs](https://developers.openai.com/plugins/reference) before depending on a bridge. |
| Codex desktop and CLI | Test the plugin inventory in a new thread. Check the executable and build before assuming discovery or rendering. See [loader observations](plugin-capabilities.md) and [release verification](release-verification.md). |
| Codex IDE or custom client | The IDE extension uses [direct MCP configuration](https://learn.chatgpt.com/docs/extend/mcp) without a plugin installer. For a custom frontend, implement [app-server](https://learn.chatgpt.com/docs/app-server) events, request resolution and cancellation in the client. |

For [OpenAI form elicitation](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#openai-form-elicitation)
on registered servers, implement MCP 2026-07-28 or later and
[multi-round-trip requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr).
Check the [protocol version](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)
and capabilities for direct connections separately.

For an application built on the Responses API choose [function calling](https://developers.openai.com/api/docs/guides/function-calling)
or [MCP servers](https://developers.openai.com/api/docs/guides/tools-connectors-mcp).
Return tool results to the model and verify the application's own approval
flow. A successful API request does not install a ChatGPT or Codex plugin.

## Google

| Target | What to ship and check |
| --- | --- |
| Gemini Enterprise on web | [Catalog plugins](https://docs.cloud.google.com/gemini-enterprise/client/enterprise/web/plugins) cover installation and connector access. For custom instructions check [skill uploads](https://docs.cloud.google.com/gemini-enterprise/client/enterprise/web/create-skills), plan, admin policy and name collisions. For tools check the [MCP data store](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/custom-mcp-server/set-up-custom-mcp-server). |
| Interactive Enterprise agent | Match [A2A v0.3 streaming and auth](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent) with [A2UI registration](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/register-and-manage-an-a2ui-agent). Use the [host catalog](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/a2ui-component-gallery-reference) for v0.8 or v0.9. Material requires v0.9. Compare the card and surface IDs against the [hosted example](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/tutorial-host-agent-cloud-run) and exercise an action. |
| Antigravity | Follow [Build plugins](https://antigravity.google/docs/build-plugins/). For a shared repo use `.antigravity-plugin/plugin.json` to avoid a root manifest conflict. Check skills, rules, agents, `hooks.json` and `mcp_config.json` with `agy plugin validate --strict ./my-plugin`, then verify the installed inventory. |
| Existing Gemini CLI extension | Check [product status](https://geminicli.com/) before targeting this client. Use [gemini-extension.json](https://geminicli.com/docs/extensions/reference/), [local testing](https://geminicli.com/docs/extensions/writing-extensions/) and [release guidance](https://geminicli.com/docs/extensions/releasing/). For Antigravity follow the [migration guide](https://antigravity.google/docs/cli/gcli-migration/) and retest the converted plugin. |

For an application calling the Gemini API, start with [function calling](https://aistudio.google.com/docs/function-calling).
Check the tool schema and the application's execution and response loop
independently of the Enterprise catalog.

## GitHub

- For Copilot CLI use the [manifest reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference).
  It documents Agent Plugins 1.0.0, 1.1.0 and legacy layouts. Check the
  installed skill and tool inventory. Treat [CLI extensions](https://docs.github.com/en/copilot/tutorials/create-an-extension)
  and [SDK callbacks](https://github.com/microsoft/copilot-sdk) as separate runtimes.
- For VS Code distinguish [agent plugins](https://code.visualstudio.com/docs/agent-customization/agent-plugins),
  [inline MCP Apps](https://code.visualstudio.com/api/extension-guides/ai/mcp),
  [webviews](https://code.visualstudio.com/api/extension-guides/webview.md)
  and [preview canvases](https://code.visualstudio.com/docs/agents/run/canvases).
  Test the actual Copilot session and extension location. Follow the
  [Copilot app canvas guide](https://docs.github.com/en/copilot/how-tos/github-copilot-app/working-with-canvas-extensions)
  for the separate app. See [checks by surface](copilot-limits.md).

## Microsoft

For Microsoft 365 Copilot, [MCP and API plugins](https://learn.microsoft.com/en-us/plugins/overview-plugins)
supply actions to a declarative agent. Validate the [app package](https://learn.microsoft.com/en-us/plugins/overview),
[agent schema](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-manifest-1.9)
and [action manifest](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/plugin-manifest-2.4)
at the targeted versions. Check [MCP Apps](https://learn.microsoft.com/en-us/plugins/plugin-mcp-apps)
for live widgets or Adaptive Card templates for declared operations.
[Test the assembled package](https://learn.microsoft.com/en-us/plugins/integrate-test-plugin-components)
with the intended tenant and authentication.
For GitHub Copilot in VS Code use the [GitHub routes](#github).

## Pi

Start with the [CLI mode](https://docs.pi.dev/latest/cli), [skills](https://docs.pi.dev/latest/skills)
and [TypeScript extension API](https://docs.pi.dev/latest/extensions).
Check [packages](https://docs.pi.dev/latest/packages), [scope migration](https://pi.dev/changelog/2026/5/7/pi-has-a-new-home),
[discovery](https://docs.pi.dev/latest/configuration) and [trust](https://docs.pi.dev/latest/security).
Exercise cancellation and narrow terminals in [TUI](https://docs.pi.dev/latest/tui).
RPC clients handle [UI requests](https://docs.pi.dev/latest/rpc-extension-ui)
and [commands](https://docs.pi.dev/latest/rpc-commands). Use explicit arguments
in print and JSON modes. For a model integration check [built-in providers](https://docs.pi.dev/latest/providers)
before registering a [custom backend](https://docs.pi.dev/latest/custom-provider).

## OpenCode

Follow [OpenCode's component guide](https://opencode.ai/docs/build/plugins/)
and [version and validation checklist](opencode.md). Select V1 or V2 before
choosing exports. V2 separates server, TUI and experimental
[desktop GUI](https://opencode.ai/docs/build/plugins/gui/). Check [skill discovery](https://opencode.ai/docs/skills/)
separately from plugin activation.

## Standards

1. [Agent Skills](https://agentskills.io/specification) defines one skill
   directory and its `SKILL.md`. [Agent Plugins](https://agent-plugins.org/specification)
   defines a package. For the 1.0.0 baseline validate [plugin.json](https://agent-plugins.org/schemas/1.0.0/plugin.schema.json)
   and optional [mcp.json](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json)
   against their respective schemas. Check [client support](https://agent-plugins.org/compatible-clients)
   and the actual loader before depending on extensions, hooks or placeholders.
2. Match the [MCP revision](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning).
   Through 2025-11-25, negotiate with `initialize`. From 2026-07-28, attach
   version and capabilities per request. Servers implement [server/discover](https://modelcontextprotocol.io/specification/2026-07-28/server/discover)
   and clients may call it. Verify [stdio framing](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)
   and [result types](https://modelcontextprotocol.io/specification/2026-07-28/basic/index).
   The iframe and Codex app-server have separate
   initialization flows. Check [transports](https://modelcontextprotocol.io/specification/latest/basic/transports),
   [tools](https://modelcontextprotocol.io/specification/latest/server/tools),
   [authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization)
   and [elicitation](https://modelcontextprotocol.io/specification/latest/client/elicitation).
   Test cancel, decline and a missing capability. A local [MCPB](https://github.com/modelcontextprotocol/mcpb)
   installs a server. A [view](https://modelcontextprotocol.io/extensions/apps/build)
   requires an [MCP Apps client](https://modelcontextprotocol.io/extensions/apps/overview)
   or a usable text fallback.
3. For agents using [A2A v0.3](https://a2a-protocol.org/v0.3.0/specification/)
   and [A2UI](https://a2ui.org/), the selected client's protocol versions
   and allowed component catalogs determine what it can render. For the
   v0.9.1 reference, compare the [protocol](https://a2ui.org/specification/v0.9.1-a2ui/),
   [A2A extension](https://a2ui.org/specification/v0.9.1-a2ui-extension-specification/),
   [JSON schemas](https://a2ui.org/specification/v0.9.1/schemas/) and
   [evolution guide](https://a2ui.org/specification/v0.9.1-evolution-guide/).
