# Open Knowledge Catalog Domains inside Claude or ChatGPT

Enable the connector or mention the plugin and ask **“Open my Knowledge Catalog domain map.”** The `list_domains` tool opens the interactive workspace in the conversation. Use `open_domain` for a specific ID or `compare_domains` to open two linked domains side by side. The selector, graph, record inspector and publication controls use the same connection and keep the target domain explicit.

| Application | Connection | Storage and identity |
| --- | --- | --- |
| Claude Desktop Chat | Local MCPB extension or local server named `catalog-domains` | Local SQLite and the user's Google Cloud CLI session or application default credentials (ADC). |
| ChatGPT Desktop Work or Codex local thread | The `semantic-curation` marketplace plugin with MCP stdio | Can share Claude Desktop's exact `KC_HOME`. |
| Claude or ChatGPT remote connector | HTTPS MCP endpoint with OAuth | Persistent SQLite and the deployment's ADC. Each instance has its own operator. |
| Claude Code or Codex CLI | Local marketplace package | The same scoped tools with structured text results. |

## Connect Google Cloud

Run `gcloud auth login` on the machine running the plugin. In the chat card, open **Google Cloud** and search for domains within the selected project and location. Choose a domain to bind, synchronize it under **Governance** and open a synchronized source under **Sources** to fetch its official entry via MCP. The domain directory reports a count even when the account can see zero domains. [Google data domains](https://docs.cloud.google.com/knowledge-catalog/docs/data-domains-manage) · [Knowledge Catalog MCP](https://docs.cloud.google.com/knowledge-catalog/docs/use-remote-mcp)

To set the project's defaults in this workspace, run the following command using the installed runtime. If the installation uses a custom `KC_HOME`, pass that directory.

```powershell
kc --home "$env:USERPROFILE/.knowledge-catalog-curator" configure --project PROJECT --location REGION
```

The local server supports `KC_GOOGLE_AUTH=gcloud`, `adc` or `auto`. Automatic mode uses ADC specified by `GOOGLE_APPLICATION_CREDENTIALS`, an available gcloud SDK session or environment ADC. Set `KC_GCLOUD_PATH` if the desktop needs an absolute path and `GOOGLE_CLOUD_QUOTA_PROJECT` for a different quota project. The HTTPS deployment defaults to ADC. Google credentials stay on the server.

For an official entry read, the server verifies the domain UID and the entry's membership in a scoped search before calling Google's `lookup_entry`. The directory and the remote MCP have independent availability indicators. The project needs the Dataplex API and the identity needs the corresponding permissions. [Remote MCP access](https://docs.cloud.google.com/knowledge-catalog/docs/use-remote-mcp)

To authorize real domain creation, an administrator uses `kc --home DIRECTORY configure --project PROJECT --location REGION --allow-project PROJECT --enable-writes`. The Google identity needs `dataplex.dataDomains.create`. Review the target project, location, domain ID and owner contact before submitting **Create domain in Google Cloud**. Check the operation from the directory, including after reopening the card. A workspace domain request creates a local editorial record. [Google DataDomain creation](https://docs.cloud.google.com/knowledge-catalog/docs/reference/rest/v1/projects.locations.dataDomains/create)

## Claude Desktop Chat

From the repository root, with `uv` installed, register the server. The installer preserves other local connectors. Pass `--home DIRECTORY` to select a custom catalog.

```powershell
uv run --script plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py register-domain-chat
```

After Claude loads the configuration, open a chat, enable `catalog-domains` and ask **“Compare Web Accessibility and Accessible Forms on the domain map.”** The controls appear in the response card. Expand the card if the host offers fullscreen mode.

To install on another machine, build the MCPB extension with its packaged source and locked uv dependencies.

```powershell
uv run --script plugins/semantic-curation/skills/knowledge-catalog-curator/scripts/curator.py package-domain-chat --output ./knowledge-catalog-domains.mcpb
```

Open the file in Claude Desktop. Use one installation method per profile so the connector appears once. Local extensions are subject to organization settings. [Claude Desktop extensions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Claude MCP Apps](https://claude.com/docs/connectors/building/mcp-apps/getting-started)

## ChatGPT Desktop Work and Codex

Register the marketplace from the repository root, then install the plugin. The initial uv invocation may download Python 3.12 and the locked dependencies.

```powershell
$repo = (Resolve-Path .).Path
codex plugin marketplace add "$repo"
codex plugin add semantic-curation@gvillarroel-plugins
```

Open **Work** or **Codex** in ChatGPT Desktop and choose a local thread. Enable **Semantic Curation** under **Plugins**, mention it in the composer and ask **“Open my Knowledge Catalog domains.”** This path uses the same runtime as Codex. Reopen the app if the plugin directory needs refreshing. [Local marketplaces](https://developers.openai.com/plugins/build/plugins#build-your-own-curated-plugin-list) · [Desktop plugins](https://developers.openai.com/plugins/deploy/desktop-only)

Compatible hosts can surface **Knowledge Catalog Domains** in a global sidebar or thread panel. Claude supports Artifacts entry points and pinning for eligible remote connectors and organizations. Hosts that negotiate context updates can pass the selected domain back to the conversation. [Claude entry points](https://claude.com/docs/connectors/building/mcp-apps/entry-points) · [ChatGPT extensions](https://developers.openai.com/plugins/build/extensions)

A new catalog starts empty. Both desktop hosts default to `.knowledge-catalog-curator` under the user's profile. To share a custom catalog, launch both connectors with the same absolute `KC_HOME`.

## Remote connectors for ChatGPT and Claude

Configure your OAuth provider for an authorization-code client with PKCE, the connector redirect URIs and the `catalog.workspace` scope. The issuer must publish authorization metadata and HTTPS JWKS and issue RS256 access tokens with `iss`, `sub`, `exp`, `aud`, `scope` and either `client_id` or `azp`. The audience must match the public `/mcp` URL exactly. [ChatGPT authentication](https://developers.openai.com/plugins/build/auth) · [MCP authorization](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)

```sh
export KC_HOME=/srv/knowledge-catalog/operator
export KC_OAUTH_ISSUER=https://id.example.org/
export KC_OAUTH_JWKS_URL=https://id.example.org/.well-known/jwks.json
export KC_OAUTH_RESOURCE=https://catalog.example.org/mcp
export KC_OAUTH_SUBJECT=operator-sub-from-your-issuer
python -I -m knowledge_catalog.domain_server cloud --host 127.0.0.1 --port 8000
```

Provide persistent storage for SQLite. Terminate HTTPS at a proxy that preserves the Host header and serves both `/mcp` and `/.well-known/oauth-protected-resource/mcp`. Configure a separate directory and authorized subject for each operator. Google reads use the instance's ADC and Google IAM. The connector's OAuth token authenticates its operator to this plugin.

Create a custom connector using that HTTPS `/mcp` endpoint in Claude or ChatGPT. Choose OAuth, link the account and invoke `list_domains` in a chat with the connector enabled. Hosts with MCP Apps support render the widget in the chat. Editorial publication belongs to the selected instance. Connect multiple clients to the same endpoint and authorized operator to share a remote catalog. [Connect ChatGPT](https://developers.openai.com/plugins/deploy/connect-chatgpt) · [MCP Apps](https://modelcontextprotocol.io/docs/extensions/apps)
