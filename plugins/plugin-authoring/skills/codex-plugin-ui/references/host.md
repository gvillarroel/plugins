# Codex UI, packaging, and policy boundaries

Inspect the local executable, command help and generated schema. Check the
[current source review](provider.md) before installation or API advice.

## Identify the layer

CLI terminal output, an app-server consumer, the desktop frontend, and the IDE
extension have separate renderers. Tools can return text, structured data,
images, and resource content without any frontend painting an App. Inspect
advertised capabilities and the actual resource/result path. A manifest links
components and tools. The [IDE extension](https://learn.chatgpt.com/docs/plugins)
currently lacks plugin support. Use [direct MCP](https://learn.chatgpt.com/docs/extend/mcp)
there and check the editor's own rendering separately.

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

1. Register the release marketplace in a clean profile. Verify its root with
   `codex plugin marketplace list`. Install a local package through the desktop
   Plugins tab and inspect the installed copy. For eligible CLI plugins use
   `/plugins`. If `codex plugin --help` advertises the corresponding commands
   and flags, use `codex plugin list --available --json` and
   `codex plugin add <plugin>@<marketplace>` for an isolated loader test.
   Start a fresh local thread with that profile and the same executable.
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

Separate the MCP server protocol from the app-server callback. For
[OpenAI form elicitation](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#openai-form-elicitation),
registered OpenAI MCP servers require MCP 2026-07-28 or later and
[multi-round-trip requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr).
Direct connections can support legacy forms. Check the actual client
capabilities before including an extended field.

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
