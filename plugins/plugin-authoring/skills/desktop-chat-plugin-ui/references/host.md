# Claude Desktop Chat routes

Consult the [provider guide](provider.md) before selecting a package.
Ordinary Chat can render an MCP App supplied by a connected MCP server.
Chat ignores a local server bundled in an account plugin. Configure it
separately in Desktop. Check [account installation and synchronization](https://support.claude.com/en/articles/13837440-use-plugins-in-claude)
separately from Desktop extension installation.

## Local and remote transport

For local Desktop Chat, configure the requested stdio entry under `mcpServers`
or package it as an MCPB Desktop Extension. Include the declared executable,
runtime dependencies, paths, and only necessary typed `user_config` fields.
Keep secrets in sensitive configuration rather than source. Validate/pack with
the matching MCPB CLI and launch the extracted bundle before claiming it works.
The installer settings form is separate from the runtime App.
[Local extensions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop),
[MCPB manifest](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md).

A remote connector must be reachable from Anthropic infrastructure. Localhost
or VPN success on the user's machine does not establish this. Keep remote
deployment within the requested scope. If a stable sandbox origin is needed
for the App's own OAuth flow, set the remote resource's `_meta.ui.domain`.
Hash the exact full configured URL with SHA-256, take the first 32 hexadecimal
characters, and append `.claudemcpcontent.com`. A trailing slash changes the
value. Omit this field for local stdio because there is no URL to hash.
[Troubleshooting](https://claude.com/docs/connectors/building/mcp-apps/troubleshooting#ui-domain-validation-fails).

## Test a fresh Desktop installation

1. Use the distributed `.mcpb` in a clean profile outside the checkout. In
   **Settings → Desktop app → Extensions → Manage → Advanced settings**, choose
   **Install Extension…**. Record the executable and dependencies actually
   available to the GUI process. If a launcher is missing, document how this
   package supplies it or how the user installs it. For a first-run download,
   test with an empty dependency cache.
2. In a new **Chat**, find the extension under **+ → Connectors**, enable it
   for that chat, and ask for the exact opening tool by name. If the extension
   is missing after installation or a configuration change, fully exit Claude
   (**File → Exit** on Windows or **Quit Claude** on macOS), relaunch it and
   recheck a new chat. Inspect the extension's runtime status and logs if it
   is still missing.
3. If Claude offers **Allow once**, record the permission prompt separately
   from tool completion. Check that the resulting card shows the expected
   first screen. For apps that can open before connecting an account, test
   both the first screen and the first authenticated read.

[Custom Desktop extensions and logs](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

## Placement and acceptance

For a global entry point, use an eligible custom or Verified remote connector
in the unified experience. On the model-visible opening tool, keep
`_meta.ui.resourceUri` and set `_meta["openai/ui"].entrypoints` to
`[{ "type": "global" }]`. Claude documents this specific shared key.
Accept `{}`, render a useful initial state without writes, refresh the connector's
tools list and test launching from Artifacts. Keep a normal tool launch for
other accounts, Community listings and local stdio.
[Display modes](https://claude.com/docs/connectors/building/mcp-apps/display-modes),
[entry points](https://claude.com/docs/connectors/building/mcp-apps/entry-points).

Inherited historical observation: Claude Desktop Chat 3.6556.2 on Windows,
October 24, 2026, completed local stdio initialization, resource read, iframe
paint, direct tools, and fullscreen on a signed-in Free account. This bounded
observation does not establish current account enablement, remote transport,
MCPB installation, Code/Cowork/mobile, or every optional browser feature.
Reproduce the requested route and record actual permission, paint, keyboard,
resize, cancel/recovery, reopen, and tool dispatch separately.

Additional bounded observation: Claude Desktop 5.1231.2 on Windows,
November 12, 2026, rendered a fresh call through an already installed Reflex XY
local stdio connector on a signed-in Free account using Haiku 5.5 Medium. The
24-hour latency plot and separate objective series painted, the lower-right
legend left the endpoint clear, the host opened its fullscreen region, and
closing it returned to inline. Native screenshots were retained locally. This
does not establish installation of another MCP package, remote transport,
Desktop Code access or every optional MCP Apps action. A native capture must
be unobscured; bring the authorized target forward before recording evidence
when the capture backend includes occluding windows.
