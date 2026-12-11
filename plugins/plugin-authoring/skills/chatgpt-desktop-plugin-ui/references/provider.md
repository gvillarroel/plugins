# OpenAI sources for ChatGPT plugins

Reviewed December 11, 2026. Record the client build, Chat or Work, thread
execution location, account and workspace restrictions. Recheck the relevant
source and the negotiated capabilities before promising a surface.

## Choose a delivery route

| Goal | Official source and decision |
| --- | --- |
| Teach a repeatable workflow | [Build skills](https://developers.openai.com/plugins/build/skills) covers triggers, supporting files and tests. Add an [MCP server](https://developers.openai.com/plugins/build/mcp-server) for live data or actions. Keep tool results useful without UI. |
| Install a local package | [Package your plugin](https://developers.openai.com/plugins/build/plugins) defines root `plugin.json`, `skills/`, optional `mcp.json` and local marketplaces. Check the installed copy after updates. Marketplace discovery alone leaves installation unverified. |
| Run on the user's computer | [Desktop-only plugins](https://developers.openai.com/plugins/deploy/desktop-only) explains bundled stdio servers, local threads and approved-partner submission. For a skills-only package requiring local execution, set `requires_local_executor` inside `extensions.com.openai`. |
| Connect a hosted service | [Connect and test](https://developers.openai.com/plugins/deploy/connect-chatgpt) covers public HTTPS, tool discovery and refreshing metadata. For private connectivity see [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Verify the workspace association and client status. |
| Protect private data | [Authentication](https://developers.openai.com/plugins/build/auth) covers OAuth discovery, PKCE and scopes. Test a missing token, an insufficient scope and an authorized call. Enforce access on the server. |
| Publish | [Submission](https://developers.openai.com/plugins/deploy/submission) covers ZIP checks, identity and review. Public remote MCP submission requires public HTTPS. A private tunnel is insufficient. ZIPs with hooks or `.app.json` references are currently ineligible. |

## Choose a UI contract

1. Start with [MCP Apps in ChatGPT](https://developers.openai.com/plugins/build/chatgpt-ui).
   Link the tool to a `ui://` resource using `_meta.ui.resourceUri`, then check
   the iframe handshake, result delivery and a scoped action. If the bridge is
   unavailable, return the same decision and evidence in text.
2. Use the [extension guide](https://developers.openai.com/plugins/build/extensions)
   for supported surfaces and the [protocol specification](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md)
   for exact payloads and capability flags. Its Desktop 26.1204 matrix lists
   file entrypoints and WebMCP as desktop-only. Recheck newer builds.
   In tool metadata `_meta["openai/ui"].entrypoints`,
   `global` and `thread` launch with `{}`. A `file` entrypoint receives
   `file.name` and opaque `file.resourceUri`. Follow the wire specification
   for dotted extensions such as `.stl`. Check `openai/resource` in
   `hostCapabilities.experimental` and use the host's resource methods.
   Preserve the default viewer when access is declined.
3. On the **resource content**, set `_meta["openai/ui"].availableDisplayModes`
   to the supported subset of `inline` and `fullscreen`. To start a model-opened
   view inline when both are offered, set `preferredDisplayMode` to `inline`.
   Static entrypoints open fullscreen. ChatGPT currently excludes `pip`.
4. For a native question, check [form elicitation](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#openai-form-elicitation).
   OpenAI-registered servers require MCP 2026-07-28 or later and
   [multi-round-trip requests](https://modelcontextprotocol.io/specification/2026-07-28/basic/patterns/mrtr).
   Direct connections can still support legacy forms. One unsupported field
   can invalidate the whole form. Offer a simpler supported question for
   missing capabilities, and honor a user's refusal.
5. Consult the [reference](https://developers.openai.com/plugins/reference) for
   CSP, navigation and legacy `window.openai` features outside those protocols.
   Keep `_meta.ui.domain` set to the app's origin for UI submissions.
   During the [widget origin migration](https://developers.openai.com/plugins/guides/widget-origin-migration),
   check both active and generated iframe origins for remote registrations.
   Test CORS and embedded pages against the exact endpoint, including its
   trailing slash. Direct Codex Desktop registrations use a different origin.

Run the relevant [host checks](host.md) in a fresh thread, including failed
auth or a declined action. Record real launch, visible change and fallback
separately from a successful tool call or browser fixture.
