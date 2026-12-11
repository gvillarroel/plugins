# Google integration routes

Reviewed against the official documentation on December 11, 2026. Identify
the product and distribution path before choosing a manifest or UI protocol.

| User goal | Deliverable and source of truth |
| --- | --- |
| Show a custom interface inside Gemini Enterprise | A hosted [A2UI agent over A2A](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/register-and-manage-an-a2ui-agent) registered by an administrator. Follow the checks below. |
| Use a plugin from Gemini on web | [Customize > Plugins](https://docs.cloud.google.com/gemini-enterprise/client/enterprise/web/plugins) bundles skills, connectors and starter prompts. Check admin enablement and authorize each connector separately. This installation guide provides no custom plugin publishing schema. |
| Supply reusable instructions on Gemini web | [Create a skill](https://docs.cloud.google.com/gemini-enterprise/client/enterprise/web/create-skills) on an eligible plan with skills enabled. Upload one `SKILL.md` or a ZIP containing exactly one such file. Check archive limits and case-insensitive name collisions before replacing an existing skill. |
| Expose tools to a Gemini Enterprise app | Create a [custom MCP server data store](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/custom-mcp-server/set-up-custom-mcp-server) inside the target app. Use Streamable HTTP and check TLS, IPv4 and action permissions. Tool discovery alone does not establish embedded UI support. |
| Build a coding agent plugin | Follow [Antigravity plugin authoring](https://antigravity.google/docs/build-plugins/). Use `plugin.json` or `.antigravity-plugin/plugin.json`, keep components at the plugin root and run `agy plugin validate --strict <directory>`. |
| Maintain an existing Gemini CLI extension | Check [transition status](https://geminicli.com/) and access first. Use the [extension reference](https://geminicli.com/docs/extensions/reference/) for `gemini-extension.json`, [local testing](https://geminicli.com/docs/extensions/writing-extensions/) and [Git or GitHub releases](https://geminicli.com/docs/extensions/releasing/). Follow the [migration guide](https://antigravity.google/docs/cli/gcli-migration/) when moving to Antigravity. |

## Gemini Enterprise agent checks

1. Choose a [host catalog](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/a2ui-component-gallery-reference).
   Basic components support A2UI v0.8 and v0.9. Material requires v0.9.
   Use host styling and verify custom components against the selected schema.
2. Compare the agent card with [Google's v0.9 sample](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/tutorial-host-agent-cloud-run).
   Match the A2UI extension URI, advertised catalog IDs and each surface's
   `catalogId`. Follow [message validation](a2ui.md) for envelopes and actions.
3. Check [A2A registration and authentication](https://docs.cloud.google.com/gemini/enterprise/docs/register-and-manage-an-a2a-agent)
   before [deployment](deployment.md). Google documents this route as Preview
   with A2A v0.3 streaming. Exercise the compatibility layer when using a v1
   SDK. Verify discovery, streaming and a round-trip action in the app.
4. If the client cannot render a compatible catalog, return plain text with
   the decision, evidence and available choices. Accept an explicit reply
   through a validated action handler or keep the result read-only.
