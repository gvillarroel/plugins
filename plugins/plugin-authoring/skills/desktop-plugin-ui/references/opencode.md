# OpenCode plugins and skills

Official documentation checked 2026-12-11. Capture `opencode --version`,
the active working directory and the actual client. Identify the server
build separately for remote connections. Keep [historical loader checks](plugin-capabilities.md#opencode)
for V1 1.18.4 and V2 2.3.2 distinct from current upstream features.

## Choose the loading contract

| Target | Executable plugin | Reusable instructions |
| --- | --- | --- |
| V1 | [Plugins](https://opencode.ai/v1/docs/plugins/) use `@opencode-ai/plugin`. Export an async function returning hooks. Discover `.opencode/plugins/review.ts` or configure `plugin` in `opencode.json`. | [Agent skills](https://opencode.ai/v1/docs/skills/) use `SKILL.md`. Extra directories go in `skills.paths` and catalog URLs in `skills.urls`. |
| V2 | [Plugins](https://opencode.ai/docs/build/plugins/) use `@opencode/plugin` for the server. Default-export `Plugin.define` with `id` and `setup(ctx)`. Discover `.opencode/plugins/review/index.ts` or configure `"plugins": ["./plugins/review"]` in `opencode.json(c)`. Configured local paths must name directories. | [Skills](https://opencode.ai/docs/skills/) accept a `skills` array of paths and HTTP catalog base URLs. Relative paths start at the active working directory. |

For both, prefer `.opencode/skills/<name>/SKILL.md` with matching `name`,
`description` and nearby resources. Verify a supporting file resolves.
For V2 server-provided skills, use `ctx.skill.transform`. A plugin's
private `skills/` directory alone offers no discovery guarantee.

When [migrating config](https://opencode.ai/docs/migrate-v1/), convert
plugin tuples to `{ "package": "./plugins/review", "options": {} }`.
[Port the implementation](https://opencode.ai/docs/build/plugins/migrate-v1)
as well. V1 object entry points with `server()` alongside V2 `setup()`
require V1 1.18.29 or later. Keep separate entry points for older builds.

## Choose V2 capabilities per client

| Package export | Implementation and boundary |
| --- | --- |
| `.` or `./server` | [Server](https://opencode.ai/docs/build/plugins/server/) registers hooks, commands, skills and tools via their domain APIs. Keep callbacks to `ctx.command.transform` and `ctx.tool.transform` synchronous and replayable. Put side effects inside the invoked handler. Use a stable ID and release owned resources on unload. |
| `./tui` | [TUI](https://opencode.ai/docs/build/plugins/cli/) uses `@opencode/plugin/tui` with its own ID. Use commands, routes, slots and theme tokens. [CLI-only plugins](https://opencode.ai/docs/cli/plugins/) go in `cli.json` under `plugins`. The CLI already loads TUI parts supplied by its server. |
| `./gui-experimental` | [Desktop GUI](https://opencode.ai/docs/build/plugins/gui/) uses `@opencode/plugin/gui` in one prebuilt CommonJS bundle. Configure the plugin in global `opencode.json(c)`. `setup` runs per window, `main` in the desktop main process. Check the exact Desktop build before promising panels or settings. |
| `./rpc` | [Plugin RPC](https://opencode.ai/docs/build/plugins/rpc/) declares typed methods and events implemented on the server. Use it for client-to-server work and keep a text command available when the client lacks the UI part. |

## Verify in the requested host

1. Check registration before invocation. V1 can inspect `opencode debug skill`.
   For V2 builds exposing the tested inventory endpoints, wait with a timeout
   for the expected ID in `GET /api/plugin` before checking `GET /api/skill`
   or `GET /api/command`. Verify the intended location and duplicate IDs.
2. Run a harmless action, an invalid input and a cancellation. Verify denied
   access leaves state unchanged. Reload and repeat once to detect duplicate
   subscriptions. Test the text route with optional UI contributions absent.
3. Test navigation, focus, resize and dismissal in the actual terminal.
   Verify Desktop activation, cleanup and multiple windows independently.
   A successful server inventory establishes registration only.
