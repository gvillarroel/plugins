# ChatGPT Desktop local and remote routes

See the [current source review](provider.md) for delivery and UI contracts.
Check capabilities in the actual Desktop build and thread. ChatGPT implements
the MCP Apps bridge. Components run in an iframe. Use the shared
resource metadata and `ui/*` methods first.
[UI architecture](https://developers.openai.com/plugins/build/chatgpt-ui).

## Desktop-only package

A bundled local MCP server uses a stdio entry in root `mcp.json` with command,
arguments, working directory, and `${PLUGIN_ROOT}` for packaged resources.
Include runtime dependencies and test from an extracted copy. Desktop-only
plugins can be installed from the ChatGPT desktop app and mentioned in local
threads. Public local-MCP submissions require approved-partner eligibility;
that gate does not prove local development is unavailable.
[Desktop-only plugins](https://developers.openai.com/plugins/deploy/desktop-only).

## First install in Work

1. Use a local project in the intended desktop profile. For a local marketplace
   archive, extract it to a persistent folder and check that each catalog source
   resolves from the root containing `.agents/plugins/marketplace.json`.
   Register that root with `codex plugin marketplace add ./.` when needed.
2. In Work, open **Plugins** and refresh the available sources.
   If the running client has cached the previous directory, fully reopen it. Then
   select the intended source and explicitly install the plugin. Confirm its
   identity and version, especially when two sources use the same plugin name.
   Start a new local conversation in the project and invoke the UI tool there.
   [Local marketplace installation](https://developers.openai.com/plugins/build/plugins#build-your-own-curated-plugin-list).
3. For a requested sidebar or conversation content tab, test the matching
   `global` or `thread` entry in the launch tool's `_meta["openai/ui"].entrypoints`.
   Call the tool with `{}` and read its `_meta.ui.resourceUri`. Verify an MCP App
   HTML resource and a usable first result in a fresh profile. A service that
   needs credentials can present a sign-in or project-selection state. Open each
   advertised launch location in the target Desktop build and record what appears.
   [Plugin extensions](https://developers.openai.com/plugins/build/extensions).
4. For chat-controlled views, expose scoped inspect and navigate actions from
   an expanded MCP App using [WebMCP](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#webmcp).
   Feature-detect `document.modelContext.registerTool` and keep direct actions
   available through the MCP Apps bridge. Ask in the conversation to switch a
   project or filter a view, then inspect the visible selection and content.
   With two views open, verify the other view retains its own selection.

## Remote connection

Remote connections use reachable HTTPS or the documented Secure MCP Tunnel.
Tunnel identity, runtime key, organization/workspace association and roles are
deployment requirements; keep credentials external. Local stdio success does
not establish remote connectivity. Refresh changed tool metadata and test in a
fresh conversation when the host caches it.
[Connections](https://developers.openai.com/plugins/deploy/connect-chatgpt),
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

## Optional UI and security boundaries

Use shared MCP Apps fields and the OpenAI MCP Extensions specification first.
Feature-detect legacy `window.openai` methods only for capabilities outside
both contracts. Keep eligibility-dependent workflows conditional. Distinguish
ephemeral component state, model context, widget persistence, and durable data.
Result `_meta` is component-only data, not an authorization mechanism.

Keep connect/resource/frame origins separate. Nested frames require the host's
documented CSP policy. Submission UI domains and trusted external-navigation
metadata have different contracts from Claude's URL-derived domain. Do not
copy Claude's hash rule. Sidebar apps, file viewers, richer forms and composer
entry points are documented extension points with surface/rollout boundaries,
not unrestricted host DOM access.
[Reference](https://developers.openai.com/plugins/reference),
[extensions](https://developers.openai.com/plugins/build/extensions).

Inherited October 24, 2026 evidence covers the signed-in web connection setup
and a synthetic standard-bridge browser fixture. It does not establish live
ChatGPT Desktop local installation, widget paint, optional APIs, or requested
display modes. Keep each of those current checks `untested` until executed in
the named build. Do not turn pending connection consent into a refusal.
