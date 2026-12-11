# More clients that load Agent Plugins

Reviewed 2026-12-11. Start with [portable contracts](providers.md#standards).
These are documented integration routes. To claim runtime support, inspect
what the target version loaded and exercise the requested action. When
multiple manifests ship together, test which one wins in a clean profile.

## Grok

The [Cursor authoring URL](https://cursor.com/docs/plugins/building) now
leads to the [Grok Build Agents Window reference](https://docs.grok.com/build/agents-window/reference/plugins).
Use root `plugin.json` for portable skills and MCP. The editor's native
`.cursor-plugin/plugin.json` also covers rules, agents, commands, hooks and
variables. Check paths because this client does not expand `${PLUGIN_ROOT}`
or `${PLUGIN_DATA}` in portable `mcp.json`. Check the [Terminal UI settings](https://docs.grok.com/build/settings/reference)
separately. [Grok Bot skills and routines](https://docs.grok.com/grok-bot/skills-routines-and-automations)
describe an in-product workflow and do not establish the editor package format.

## Kiro

[Create powers](https://kiro.dev/docs/powers/create/) describes root
`plugin.json`, activation keywords, skills and optional `mcp.json`.
Test a matching and unrelated prompt. Check Kiro CLI 3.9.0 or later and
Agent Plugins 1.1 support before adding root `hooks.json`. Treat `POWER.md`
as a legacy format.

## Perplexity

For [Perplexity Computer](https://www.perplexity.ai/help-center/en/articles/2026100802-create-or-upload-a-custom-plugin)
prepare a ZIP or public GitHub source with at least one skill or connector.
Put remote HTTPS servers in `mcp.json`. Replace local stdio dependencies
before upload. Check archive limits, plan and administrator permissions.

## Devin

The [Devin CLI loader](https://docs.devin.ai/cli/extensibility/plugins/overview)
prefers `.devin-plugin/plugin.json`, then `.claude-plugin/plugin.json`, then
root `plugin.json`. Match the MCP filename to the chosen format. Verify
command hooks separately from prompt hooks in cloud sessions and check
the configured identity for each execution location.

## OpenHands

For [OpenHands SDK 1.49.2 and later](https://docs.openhands.dev/overview/agent-plugins)
root `plugin.json` selects portable discovery even when a native or Claude
manifest is present. A broken root manifest blocks fallback. Inspect the
resolved components before testing a tool.

## OpenClaw

The [bundle mapping](https://docs.openclaw.ai/plugins/bundles) distinguishes
portable, Codex, Claude and Cursor bundles from native plugins. Inspect
detected and executable capabilities separately with `openclaw plugins inspect <id>`.
In a fresh session verify that a mapped MCP tool actually starts and runs.

## Hermes

The [Hermes authoring guide](https://hermesagent.com/docs/developer-guide/plugins)
distinguishes portable v1.0.0 skills and MCP from native `plugin.yaml` and
`register(ctx)` integrations. Check enablement after installation and
server name collisions. For trusted native code, run `hermes plugins doctor`
in isolation and verify the intended registry.

## NanoClaw

Use [NanoClaw templates](https://github.com/nanocoai/nanoclaw/blob/main/docs/templates.md).
Target the exact 1.0.0 manifest, keep secrets out of `mcp.json` and check
`templateReport` for skipped entries. Verify channel wiring independently
of template creation. Scheduled tasks start paused.

## Command Code

[Command Code](https://commandcode.ai/docs/plugins) reads the 1.0.0 root
manifest and immediate skill directories. A Claude-only manifest is
insufficient. Check the installed copy under the manifest name and invoke
a skill or server after a fresh start.
