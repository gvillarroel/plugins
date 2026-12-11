# Anthropic guidance for Claude Desktop Chat

Reviewed 2026-12-11. Record the client build, conversation type, organization,
connector route and SDK versions. Recheck the linked feature page before
promising optional behavior.

## Choose what to ship

Start with [plugin support by app](https://claude.com/docs/plugins/platform-support)
and [plugin structure and testing](https://claude.com/docs/plugins/build).

| Target | What to build and verify |
| --- | --- |
| Account plugin in Chat | Put metadata in `.claude-plugin/plugin.json` and instructions in `skills/<name>/SKILL.md`. Chat treats Markdown commands as skills. A fixed remote URL in `.mcp.json` still requires the user to connect the service. Chat ignores URLs containing `${user_config.*}`. |
| Local Desktop Chat | Chat skips a plugin's bundled local servers, including MCPB. Install a **separate** Desktop extension or use `claude_desktop_config.json` with `mcpServers`. The [local example](https://claude.com/docs/connectors/building/mcp-apps/getting-started) exercises this route. |
| Cowork and unified conversations | Cowork can start plugin-local servers in sessions running on the user's computer. Provide defaults for referenced configuration options. Agents and hooks load in Cowork and the unified experience. Ordinary Chat skips them. |
| Claude Code | Use the [Code components reference](https://code.claude.com/docs/en/plugins/components) for native Mods, LSP, themes and other Code extensions. Top-level `bin/` prevents installation in Chat and Cowork. |

For a local installer, use [Anthropic's MCPB guide](https://claude.com/docs/connectors/building/mcpb)
and the [manifest schema](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md).
From the bundle root with `manifest.json`, run `mcpb validate .` then
`mcpb pack . ../example.mcpb` with a compatible [CLI](https://github.com/modelcontextprotocol/mcpb/blob/main/CLI.md).
Test the extracted bundle and the [actual installation](host.md#test-a-fresh-desktop-installation).

For [remote MCP](https://claude.com/docs/connectors/building), prefer Streamable
HTTP over HTTPS. Check the selected authentication method and
[test the connector](https://claude.com/docs/connectors/building/testing) from Claude.
Keep local-only data local. A custom connector and a directory listing can have
different permissions, including file transfer.

## Verify the interaction

1. Follow the [MCP App quickstart](https://claude.com/docs/connectors/building/mcp-apps/quickstart)
   and [design guidelines](https://claude.com/docs/connectors/building/mcp-apps/design-guidelines).
   Check the linked resource, text fallback, structured result and a direct
   action using [the bridge checklist](mcp-apps.md).
2. Check [display modes](https://claude.com/docs/connectors/building/mcp-apps/display-modes).
   Both side panel and full screen report `fullscreen`. Compare the mode
   returned by `requestDisplayMode` with the request and keep inline usable.
3. Gate [app tools](https://claude.com/docs/connectors/building/mcp-apps/app-tools)
   and [global entry points](https://claude.com/docs/connectors/building/mcp-apps/entry-points)
   on remote transport, unified experience and organization access. Embedded
   websites also require a remote connector. With a local server, rely on a
   tool call that opens a card and controls that call server tools.
4. If the call succeeds but the view is blank, use [Claude troubleshooting](https://claude.com/docs/connectors/building/mcp-apps/troubleshooting)
   to inspect bridge startup, size, content policy, result size and origin.
   Record consent, tool completion and visible paint separately.
