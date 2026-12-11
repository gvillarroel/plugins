# GitHub Copilot UI boundaries

## Contents

[Routes](#choose-the-integration), [restrictions](#documented-host-restrictions),
[observations](#empirical-observations),
[recipes](#reusable-decision-recipes).

Documentation reviewed December 11, 2026. Identify client, harness, build
and policy first. A Claude model in a Copilot session still uses Copilot's
UI contract. For [Microsoft 365 Copilot](https://learn.microsoft.com/en-us/plugins/overview-plugins),
distinguish the app package from its declarative agent's MCP or API actions.
Consumer Microsoft Copilot is another product.

## Choose the integration

| Need | Implementation and first check |
| --- | --- |
| Distribute a CLI plugin | Follow the [CLI manifest reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference). For Agent Plugins 1.0.0 or 1.1.0, use the exact root `plugin.json` schema, `skills/<name>/SKILL.md` and, for MCP, root `mcp.json` with the matching schema version. Unsupported Agent Plugins versions are rejected. Check `copilot skill list --json` for the expected plugin source. |
| Add CLI behavior or forms | A [CLI extension](https://docs.github.com/en/copilot/tutorials/create-an-extension) runs JavaScript under Node.js. Verify experimental support and trust first. Legacy manifest `extensions` can specify code paths. In Agent Plugins it holds namespaced client data. |
| Embed an agent in your own UI | Check the [Copilot SDK runtime and migration notes](https://github.com/microsoft/copilot-sdk). SDK v2 defaults to an in-process runtime separate from CLI. Pin the SDK and runtime, provide the UI callbacks, then test decline and cancellation with the installed types. The SDK 1.x observations below describe that older pairing only. |
| Add an editor agent workflow | Package skills and MCP tools as a [VS Code agent plugin](https://code.visualstudio.com/docs/agent-customization/agent-plugins). Check enablement for the selected harness and workspace in the installation interface. The editor and `/plugin` inventories are separate. [Chat participants](https://code.visualstudio.com/api/extension-guides/ai/chat) are deprecated, available for Local compatibility and unsupported in the Copilot harness. |
| Access live editor state or own a panel | Use a VS Code extension with a [language model tool](https://code.visualstudio.com/api/extension-guides/ai/tools) for editor APIs or a [webview](https://code.visualstudio.com/api/extension-guides/webview.md) for an HTML panel. Test the command and panel in the extension host. |
| Show a form or visual result in chat | Use [MCP elicitation](https://code.visualstudio.com/api/extension-guides/ai/mcp) for a simple question. For an interactive tool result, use an experimental MCP App. Check the connected renderer and preserve a useful text result. |
| Share a persistent visual artifact | Verify a canvas extension in the specific [VS Code session](https://code.visualstudio.com/docs/agents/run/canvases) or [GitHub Copilot app](https://docs.github.com/en/copilot/how-tos/github-copilot-app/working-with-canvas-extensions). Check open, edit and reopen. |
| Connect a custom frontend to CLI | [ACP](https://docs.github.com/en/copilot/reference/copilot-cli-reference/acp-server) is in public preview. Start with `copilot --acp --stdio`, negotiate capabilities and render supported events in the frontend. |

## Documented host restrictions

For a [tool and MCP App resource](https://modelcontextprotocol.io/extensions/apps/build),
set `_meta.ui.resourceUri` on the tool to the exact `ui://` URI served by the
resource handler with MIME type `text/html;profile=mcp-app`. These limits
apply to the [VS Code MCP Apps renderer](https://code.visualstudio.com/api/extension-guides/ai/mcp#mcp-apps).

| Method or feature | Restriction | Evidence |
| --- | --- | --- |
| Display mode | `inline` only; no `fullscreen` or `pip`. | documented |
| `sendMessage` | Fills the chat input; does not submit it. | documented |
| `updateModelContext` | Appears as a context attachment. | documented |
| Clipboard write | Supported by the documented host contract; still test policy and interaction. | documented; conditional |
| Camera, microphone, geolocation | Not supported in this MCP Apps surface. | unsupported |
| Network and embedded content | Sandboxed iframe; declare `connectDomains`, `resourceDomains`, and `frameDomains` in CSP metadata. | documented; conditional |

[VS Code canvases](https://code.visualstudio.com/docs/agents/run/canvases)
are in preview. Enable `chat.canvases.enabled` before creating a **new**
Copilot harness session. Initialize it with a first message when a model
turn is authorized. Verify the extension on the host running the session.

- Locally hosted sessions support Chat view and the Agents window. The Agents
  window also supports separate chat windows and remote Agent Hosts.
- For a [remote Agent Host](https://code.visualstudio.com/docs/agents/run/canvases#use-canvases-on-a-remote-agent-host),
  also check `workbench.browser.enableRemoteProxy` and the remote connection.
- Claude, Codex and Local harnesses and browser clients lack this surface.
  Offer a text summary or an independently opened artifact instead.

The GitHub Copilot app can show plugin-bundled canvases in its side panel.
Terminal rendering needs separate evidence.

## Empirical observations

The October 24–25, 2026 Windows [UI study](capability-offerings.md) covered
CLI 1.0.75 and 1.0.103. See the separate [CLI 1.0.114 package checks](plugin-capabilities.md#github-copilot-cli)
for loader behavior. Those checks do not retest UI rendering.

All probes used Windows and synthetic data with **zero model inference**.
No Copilot allowance was consumed by a model request. The terminal
probe used an offline configuration and an unreachable local provider; no
natural-language prompt was sent. Its `/usage` view reported zero messages.

| Probe | Actual result | Evidence layer |
| --- | --- | --- |
| Existing CLI `--version` | `1.0.75`; its ACP `agentInfo.version` reported `1.0.73`. Preserve both values. | observed-working; installed CLI |
| Task-local CLI | Official npm Windows binary `1.0.103`; ACP also reported `1.0.103`. | observed-working; installed CLI |
| ACP `initialize` on both builds | Protocol 1; image input advertised, audio false, embedded context true. | observed-working; protocol negotiation |
| ACP `ui/show` on both builds | JSON-RPC `-32601`, method not found. This excludes that invented method only. | observed-working negative check; request rejected as expected |
| CLI 1.0.103 extension `session.ui.confirm` | Real terminal Yes/No/Other dialog; accepting Yes returned `true`. | observed-working; actual terminal UI |
| CLI extension `select` | Real Alpha/Beta picker; selecting Beta returned `"Beta"`. | observed-working; actual terminal UI |
| CLI extension `input` and cancellation | Typed `synthetic` returned that string; Escape on the next input returned `null`. | observed-working; actual terminal UI |
| Same terminal's negotiated capabilities | `elicitation:true`, `mcpApps:false`, `canvases:true`, `extensions:false`. Capability presence alone does not prove a canvas painted. | observed-working; negotiated capabilities |
| Bare SDK consumer, SDK 1.0.26 / CLI 1.0.103 | No renderer/callback: elicitation, MCP Apps, canvases all false; `confirm` threw the explicit unsupported-host error. | observed-working expected gate check; native UI untested |
| SDK with explicit elicitation callback | Elicitation true; correct `confirmed:true` field returned true. Wrong `value:true` field returned false. Provider requests: zero. | observed-working field-contract checks; consumer callback, not native UI |
| Task-local VS Code install | `1.143.1`; bundled GitHub Copilot Chat `0.71.0` on disk. | observed-working; local install |
| Marketplace extension install attempt | Rejected older Copilot Chat `0.48.1` because bundled `0.71.0` cannot be downgraded. | observed-failed; install guard |
| VS Code native webview, scripts default | No script message received; `enableScripts` false. Positive enabled-script control below passed. | observed-working; real extension host |
| Native webview, scripts enabled | Button handler and `acquireVsCodeApi().postMessage` worked; `require` and `process` undefined. | observed-working; real extension host |
| Native webview DOM boundary | Immediate wrapper parent document readable; top application document raised `SecurityError`. | observed-working isolation check; top access refused as expected |
| Native webview nonce CSP and lifecycle | Approved script ran; unapproved inline script blocked with `script-src-elem`; disposal callback fired. | observed-working; real extension host |
| Copilot chat MCP App paint, mode request, clipboard, device permission | Not exercised in a signed-in Copilot chat session. The native extension test host exposed no Copilot extension in its runtime inventory. | untested; documentation remains separate |
| Native canvas visual rendering | `canvases:true` was observed in CLI 1.0.103, but no canvas was opened. | conditional; untested paint |

ACP audio flags do not describe every Copilot voice feature. Wrapper access
does not grant app-document access; canvas capability is not painted HTML.
The observed `extensions:false` flag did not prevent this extension from
loading; do not interpret it as an empty extension inventory.

The October 25 checks passed 11 inventory commands, 15 real SDK callback cases,
two ACP cases and eight ordinary VS Code extension-host checks, with zero model
prompts and zero requests at the SDK provider guard.
In that SDK consumer, confirmation accept returns `true`, while decline and
cancel both return `false`; selection cancel and input decline return `null`.
Interpret the method and request action together, not a universal false/null
mapping. These callback outcomes do not establish terminal key behavior.
Webview JSON state survives content replacement, while a disposed/new panel
loses it; dark theme variables,
validated 7-to-8 actions, refused unknown actions, CSP and disposal are observed.
The test runtime has no Copilot extension metadata, so this is not Copilot chat
paint. The earlier visible study workspace was in Restricted Mode with Models
unavailable and Sign In present. A later human-reviewed/reopened workspace no
longer showed Restricted Mode, but still required sign-in to use Copilot models.
Scoped logs recorded a Copilot Chat activation attempt and later orderly host
termination, without an observed activation-failure stack. Neither activation
nor cleared workspace trust establishes signed-in chat readiness or app paint.
The user then chose to continue without sign-in; actual MCP App/canvas
acceptance remains untested. Task profile arguments also
did not prevent VS Code's automatic shared-storage write outside that profile.

An exact-CS1/English probe passed 24 checks over real MCP stdio and an
offline synthetic browser, including valid/invalid/recovery state, context
without a model message, sandbox denial, keyboard focus and three viewport
widths. This validates that fixture, not its delivery inside Copilot Chat.

## Reusable decision recipes

### `copilot-ui-cli-forms`

- Trigger/input: a terminal plugin needs confirmation, a choice, or short text.
- Rule: for a standalone extension, place `extension.mjs`, `extension.cjs` or
  `extension.js` under `.github/extensions/NAME/` (project) or
  `~/.copilot/extensions/NAME/` (user). In a trusted test session, check
  `--experimental` support before enabling it. Use the negotiated
  `session.ui` methods only when `capabilities.ui.elicitation` is true. Return
  typed results from the requested field names. Treat `false` and `null`
  explicitly; cancellation is not acceptance.
- Fallback/check: provide a text workflow when the capability is absent; test
  accept, alternate choice, and Escape without asking a model to generate UI.
- Evidence: CLI 1.0.103 terminal forms passed. CLI extensions are experimental;
  pin tested versions. See [CLI extension tutorial](https://docs.github.com/en/copilot/tutorials/create-an-extension).

### `copilot-ui-vscode-apps`

- Trigger/input: a server tool returns an interactive dashboard or form.
- Rule: use the MCP Apps resource contract and the host restriction table above.
  A button requesting a follow-up must tolerate a drafted, unsent message.
- Fallback/check: retain useful text tool output; verify the resource loads,
  inline layout works, the input receives the draft, and context is attached.
- Evidence: current official host contract; signed-in Copilot paint untested.

### `copilot-ui-vscode-webview`

- Trigger/input: a full VS Code extension owns an editor-side HTML panel.
- Rule: restrict `localResourceRoots`, keep scripts disabled unless required and
  use a narrow CSP. For interactive panels set `enableScripts: true`, call
  `acquireVsCodeApi()` once and use its `postMessage` bridge.
  Keep privileged actions in extension code and validate every
  incoming message. A VS Code extension is a separate installation surface.
- Fallback/check: test disabled/enabled scripts and CSP denial. Check the top
  application boundary, not only the immediate iframe wrapper. Close the panel
  and verify disposal.
- Evidence: five actual extension-host checks passed on VS Code 1.143.1; this
  does not establish MCP Apps in Copilot chat.

### `copilot-ui-native-canvas`

- Trigger/input: a shared editable artifact needs a persistent visual surface.
- Rule: identify Copilot app versus VS Code Agent Host; apply documented
  canvas exclusions and check actual renderer negotiation before declaring
  support. Extensions packaged by a plugin can contribute canvases.
- Fallback/check: preserve text or provide a separately identified browser
  artifact. Observe open, interaction, action response, close, and reopen in
  the named host; a registration or `canvases:true` result is insufficient.
- Evidence: documented support/exclusions; CLI capability observed; paint untested.

### `copilot-ui-acp-client`

- Trigger/input: an editor or custom frontend integrates the CLI agent.
- Rule: ACP carries negotiated content and session events; the integrating
  frontend supplies its own presentation. Never invent `ui/show` or infer
  an HTML renderer from image-input support.
- Fallback/check: initialize first and respect advertised capabilities. Avoid
  `session/prompt` during transport tests. See [Copilot ACP server](https://docs.github.com/en/copilot/reference/copilot-cli-reference/acp-server).
- Evidence: both tested builds initialize; `ui/show` failed consistently.

### `copilot-ui-budget`

- Trigger/input: an investigation has a limited Copilot allowance.
- Rule: inventory/version/help, local validation, protocol negotiation, and
  direct extension commands before model work. Use task-owned config/data
  directories. Do not rely on `--max-ai-credits` as a zero-cost guard: tested
  help requires a minimum of 30 and calls it a soft cap; hidden compaction can
  count. Distinguish zero inference from zero total network traffic.
- Fallback/check: test offline against a local endpoint that cannot run a
  model, inspect provider request count and native usage, and preserve failures.
  CLI 1.0.103 rejects the removed `--no-remote` flag; recheck current help.
- Evidence: zero-model CLI, SDK, terminal, and VS Code probes on the snapshot date.
