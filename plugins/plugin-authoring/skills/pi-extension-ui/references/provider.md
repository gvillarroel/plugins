# Pi Coding Agent authoring reference

Official documentation checked 2026-12-11. Record `pi --version` and the
[CLI mode](https://docs.pi.dev/latest/cli). The links below track upstream.
Use [the Pi 1.4.0 examples and RPC checks](pi-extensions.md) for the bundled
baseline. Verify newer APIs against the target build before using them.

## Pick the smallest entry point

| Need | Pi contract |
| --- | --- |
| Reusable instructions | [Skills](https://docs.pi.dev/latest/skills) use `.pi/skills/<name>/SKILL.md` with a descriptive `name` and `description`. Keep references relative. `/skill:<name>` loads instructions for the model. |
| Deterministic slash command | [Extensions](https://docs.pi.dev/latest/extensions) default-export a factory receiving `ExtensionAPI`. Use `pi.registerCommand`, validate explicit arguments and handle cancellation before writing state. |
| Model-callable operation | Use `pi.registerTool` with a parameter schema and structured result. Share the command's domain function. Check authorization in the operation, even with a valid schema. |
| Connect a model backend | Check [built-in providers](https://docs.pi.dev/latest/providers) first. For a [custom provider](https://docs.pi.dev/latest/custom-provider), call `pi.registerProvider` in the factory for startup discovery. Keep credentials and payloads out of logs. The chosen model leaves the UI mode unchanged. |

## Select the renderer

| `ctx.mode` | Implementation and fallback |
| --- | --- |
| `tui` | Prefer built-in dialogs. For a [custom terminal component](https://docs.pi.dev/latest/tui), respect column widths, redraw on resize and resolve `done` once on success or Escape. |
| `rpc` | `ctx.hasUI` is true. A client must handle [dialog requests](https://docs.pi.dev/latest/rpc-extension-ui) by ID. Notifications need no reply. `custom()` returns `undefined`. Offer explicit arguments when the client lacks callbacks. |
| `json` | UI methods are inactive. Use explicit arguments and inspect the JSONL events. Keep stdout free of ad hoc logging. |
| `print` | No dialogs. `--print` reserves stdout for final assistant text. For a command without a model turn, give the human a stderr notice. Use `--mode json` for machine-readable results. |

## Package and verify

1. Follow the [scope migration](https://pi.dev/changelog/2026/5/7/pi-has-a-new-home).
   From Pi 0.74.0, import `@earendil-works/pi-coding-agent` and
   `@earendil-works/pi-tui`. Update old `@mariozechner/*` imports and
   peer declarations together. Use `typebox` for new TypeBox schemas.
2. Test one file with `pi -e ./view-mode.ts`. For [project discovery](https://docs.pi.dev/latest/configuration),
   put it under `.pi/extensions/` and check [project trust](https://docs.pi.dev/latest/security).
   Extensions run with the process's permissions. Start resources lazily,
   release them on `session_shutdown` and test `/reload` for duplicate handlers.
3. [Packages](https://docs.pi.dev/latest/packages) can use conventional
   `extensions/`, `skills/`, `prompts/` and `themes/` directories. When
   declaring resource paths under `pi` in `package.json`, include every intended root.
   Put host-provided imports in `peerDependencies` with `"*"`. Supply the
   package's own dependencies separately for local paths.
4. For [RPC commands](https://docs.pi.dev/latest/rpc-commands), verify
   discovery, a real choice, cancellation, an invalid argument and recovery.
   Check the result and absence of model turns independently of
   `data.disposition === "handled"`. Exercise the terminal separately.
