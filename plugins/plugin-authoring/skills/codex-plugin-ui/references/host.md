# Codex UI, packaging, and policy boundaries

Source review: November 11, 2026. Inspect the local executable/help/schema and
fetch current official guidance before installation or API advice.
[Packaging](https://developers.openai.com/plugins/build/plugins),
[MCP UI](https://developers.openai.com/plugins/build/chatgpt-ui),
[app-server](https://developers.openai.com/codex/app-server),
[MCP setup](https://learn.chatgpt.com/docs/extend/mcp).

## Identify the layer

CLI terminal output, an app-server consumer, the desktop frontend, and the IDE
extension have separate renderers. Tools can return text, structured data,
images, and resource content without any frontend painting an App. Inspect
advertised capabilities and the actual resource/result path. A manifest links
components and tools; it is not a renderer. Current documentation distinguishes
plugin installation surfaces from IDE extension support; direct MCP support is
a separate question. [Plugin surfaces](https://learn.chatgpt.com/docs/plugins).

An owned client may render its own dashboard and callbacks using app-server.
Implement auth/context, request IDs, timeouts, cancellation, and event lifecycle
there. This proves that client, not stock desktop/IDE paint. When a stock host
route has not been executed, label it `untested`, not impossible or exclusive.

## Packaging and executing loaders

Portable root `plugin.json` and `mcp.json` use distinct schemas. OpenAI-specific
metadata goes under `extensions.com.openai`. The supported compatibility
`.codex-plugin/plugin.json` layout has a different schema; renaming files cannot
convert it. Use the bundled packaging reference for minimal JSON and clean-copy
checks. Prefer a project-local catalog for a scoped trial.

Inherited October 25, 2026 observations: npm Codex 0.145.0 discovered/installed
the portable package but returned no plugin servers in the tested app-server
thread. Desktop-bundled 0.164.0-alpha.11.1 connected its server and passed an
exact direct tool call. This is a bounded loader comparison, not a universal
version cutoff or frontend paint result. Verify catalog, install, server list,
and real tool separately through the binary that actually runs the work.

## Verify an installed plugin

1. Register the release marketplace in a clean profile. Use
   `codex plugin marketplace list` and `codex plugin list --available --json`
   to identify its source and plugin ID, then install with
   `codex plugin add <plugin>@<marketplace>`. Start a fresh local thread with
   that profile and the same executable.
2. In its app-server, use `mcpServerStatus/list` with the thread ID. Wait for a
   ready or failed startup result and locate the expected server and tool. For
   an installed plugin returning zero tools, inspect the launch error and the
   declared executable in the desktop process's environment. For example, a
   package declaring `uv` can fail with “program not found” on a machine with
   Python already installed. Resolve the launcher, restart the desktop loader,
   and repeat the same call. If the launcher downloads a runtime or packages,
   repeat first use with empty download caches.
3. Call the advertised tool with `mcpServer/tool/call` in that thread. For a
   UI tool, pass its advertised resource URI to `mcpServer/resource/read` and
   check the returned media type, HTML and first tool result. Record the
   executable, build, plugin version and result. Verify any claimed visual
   placement separately in the requested frontend. [App-server protocol](https://learn.chatgpt.com/docs/app-server).

## Elicitation and actual consent

Host forms and URL elicitation are distinct from an app-owned form. Inspect
supported schema, policy, callback delivery, and the visible frontend. In the
historical CLI/app-server probe, `never` declined forms and `on-request`
forwarded callbacks. Do not generalize that result across builds or manufacture
consent by retrying with a different policy. Cancellation is not acceptance.
Keep native permission UI and accessibility styles host-owned.

Validate an ephemeral synthetic app-server thread's MCP status and direct tool
before a model turn. Preserve logs without credentials. A successful backend
callback, returned HTML, or ordinary browser test does not establish stock
desktop/IDE/TUI paint, keyboard focus, or form placement.
