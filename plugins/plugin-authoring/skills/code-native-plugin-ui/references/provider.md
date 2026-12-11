# Anthropic guidance for Claude Code plugins

Reviewed 2026-12-11. Use the [platform matrix](https://claude.com/docs/plugins/platform-support)
to separate Claude Code from Chat and Cowork. An account plugin can sync into
Code. A local Code install does not publish the plugin to the user's account.

## Pick the smallest component

Use [plugin components](https://code.claude.com/docs/en/plugins/components)
for file locations and runtime behavior, then the [manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference)
for paths, inline declarations, configuration and versioning.

| Need | Component and check |
| --- | --- |
| Model-led guidance | Put `SKILL.md` in `skills/review/`. In a plugin called `sample` the default invocation is `/sample:review`. Check invocation and automatic selection independently. |
| Delegation, tools or lifecycle actions | Use `agents/*.md` for subagents, `.mcp.json` for MCP servers or the `hooks` key in `hooks/hooks.json` for settings hooks. Exercise the actual event or discover and invoke the tool. |
| Native commands or panes | [Create a Mod](https://code.claude.com/docs/en/plugins/mods/create). Use `.claude-plugin/plugin.json` and `hooks/hooks.json` with `"modules": ["./register.ts"]` pointing to a module exporting `register`. Check the registered command through the real event path. |

Claude Code can discover conventional components without a manifest.
Mods require one. Keep components outside `.claude-plugin/`. Check the
[Mod files and type rules](https://code.claude.com/docs/en/plugins/mods/reference)
when using `$.state` or declaring a namespace. Use the running version's type
declarations for methods, fields and props.

## Check what actually draws

[Where Mods run](https://code.claude.com/docs/en/plugins/mods/overview#where-mods-run)
and the [native UI guide](https://code.claude.com/docs/en/plugins/mods/interface)
give the following baselines. Individual sites and elements can require newer builds.

| Surface | Check before relying on UI |
| --- | --- |
| Terminal | `claude --version` ≥ 2.1.287. An editor's integrated terminal uses the terminal renderer. |
| Desktop Code | Check `/status` in a local Code session for bundled Claude Code ≥ 2.1.286. Desktop WSL sessions lack plugins. An SSH session cannot use a Mod installed only on the local machine. |
| VS Code chat panel | Check extension ≥ 2.1.299, or ≥ 2.1.304 when feature flags are unavailable. Match `surface === "vscode"`. Verify focus manually because the panel ignores `autoFocus` and button hotkeys. |
| `claude -p` or Agent SDK | Hooks can execute without any visible UI. Return useful text. Check cloud sessions independently for plugin delivery and rendering. |

## Verify loading, then behavior

1. Use the [CLI reference](https://code.claude.com/docs/en/plugins/cli-reference)
   to validate each plugin directory separately from the marketplace. Review
   the reported hooks and calls before loading third-party code.
2. [Test the Mod](https://code.claude.com/docs/en/plugins/mods/test) with
   `claude plugin test`. Follow [the starter checks](native-authoring.md#validate-a-copied-package)
   for authentic events, cancellation and text fallback.
3. Check the [install scope](https://code.claude.com/docs/en/plugins/install)
   and active Mods in `/plugin`. A plugin can load its skills while
   `disableAllHooks` or `allowManagedModsOnly` prevents a user Mod from running.
   `--safe-mode` also disables other customizations. Respect those settings.
   Check placement, interaction and reopening in each
   claimed frontend. Keep unobserved outcomes explicitly untested.
