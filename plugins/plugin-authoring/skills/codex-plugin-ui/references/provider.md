# OpenAI sources for Codex plugins

Reviewed December 11, 2026. Capture the executable path, version, frontend,
profile, project trust and effective policy. Recheck the current documentation
and matching binary before relying on a command or protocol field.

## Select the integration

| Target | Official source and decision |
| --- | --- |
| Desktop or CLI | [Plugin availability](https://learn.chatgpt.com/docs/plugins) covers the desktop browser, CLI `/plugins`, authentication and desktop-only restrictions. Verify that the specific plugin is available on that surface. |
| IDE extension | [Direct MCP setup](https://learn.chatgpt.com/docs/extend/mcp) covers stdio and Streamable HTTP. The IDE extension currently has no plugin installer. Configure the server via `codex mcp` or `config.toml`. Project settings require trust. Test a tool independently of bundled skills and hooks. |
| Skill or tool | [Build skills](https://developers.openai.com/plugins/build/skills) covers triggers and resources. [Build an MCP server](https://developers.openai.com/plugins/build/mcp-server) covers action schemas, annotations and elicitation. Enforce authorization on the server and keep structured results plus usable text. |
| Interactive view | [MCP Apps UI](https://developers.openai.com/plugins/build/chatgpt-ui) defines the resource and bridge. Verify rendering per frontend. Direct Codex Desktop widget origins are registration-based. Keep a text route for clients without the bridge. |
| Custom client | [Codex app-server](https://learn.chatgpt.com/docs/app-server) defines initialization, server requests, events and experimental fields. Implement the renderer and cancellation in that client. |

## Package and distribute

Follow [Package your plugin](https://developers.openai.com/plugins/build/plugins)
and the [portable examples](portable-packaging.md). Use root `plugin.json`,
`skills/` and optional `mcp.json` with an explicit transport per server.
The current creator scaffold can emit `.codex-plugin/plugin.json` and
`.mcp.json`. Convert their schemas explicitly. An inline `extensions.com.openai`
object replaces the **entire** compatibility overlay, even when empty.
Root identity and portable components remain authoritative.

- A repo catalog at `.agents/plugins/marketplace.json` provides discovery.
  Resolve paths from the marketplace root. Verify installation, the enabled
  state of `plugin@marketplace` and the loaded copy in a fresh thread.
- A manual desktop installation can include lifecycle hooks. Verify the
  current hook definition is trusted and its script is present before relying
  on it. [Public submission](https://developers.openai.com/plugins/deploy/submission)
  currently excludes hooks and `.app.json` references.
  [Local MCP submissions](https://developers.openai.com/plugins/deploy/desktop-only)
  require approved-partner access.

## Validate the executing client

1. Generate the matching contract with
   `codex app-server generate-json-schema --out ./schemas` in a test directory.
   Complete `initialize` and `initialized`. Opt into experimental APIs only
   for features actually implemented by this client.
2. Follow the [installed-plugin checks](host.md#verify-an-installed-plugin).
   Use thread-scoped `mcpServerStatus/list`, follow pagination and request
   `detail: "full"` for resources. Check a real tool call and resource read
   before testing the target UI.
3. For `mcpServer/elicitation/request`, distinguish `form`, `url` and
   `openai/form`. The extended variant requires
   `initialize.params.capabilities.mcpServerOpenaiFormElicitation`.
   Exercise accept, decline and cancel. Send null content for decline or
   cancel, then check `serverRequest/resolved`. Preserve policy refusals.
