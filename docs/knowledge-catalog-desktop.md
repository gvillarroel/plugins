# Open Knowledge Catalog on another computer

Choose **Knowledge Catalog Reader** to browse a Google publication. Choose **Semantic Curation** to manage an editorial workspace. A new computer starts with its own local workspace. The Reader can open a Google domain using its project and location without copying the original computer's database.

## Open a native plugin surface

Install **Knowledge Catalog Reader 1.17.0** from the marketplace for these two routes. The Reader uses the same domain references, Google permissions, and revision filters from either host.

| Host | Where to open the Reader | How to select a project |
| --- | --- | --- |
| ChatGPT Desktop Work | Select **Knowledge Catalog Reader** in the app sidebar, or add its content tab in a conversation's side panel. Both open directly. | Open the installed plugin's settings. Set **Default Google Cloud project** and **Default Google Cloud location** for new local views. Use the project selector in an open view for that view alone. |
| Claude Desktop **Code** or Claude Code terminal | Enter `/catalog` in the Claude Code prompt. Claude renders a Mod pane with its own controls. | Enter `/catalog project` for the selector, or `/catalog project example-project us-central1` to open a scoped directory. |

ChatGPT owns the sidebar, tab, and settings controls. The domain graph in that tab uses an MCP App rendered in ChatGPT's sandbox. In a compatible desktop client with the marketplace installed, the Reader home also has this desktop link:

```text
codex://plugins/knowledge-catalog-reader@gvillarroel-plugins/app/open_catalog_reader
```

For editorial work in ChatGPT, select **Knowledge Catalog domains** from the Semantic Curation plugin in the sidebar or the conversation panel. The Reader browses Google publications. Semantic Curation provides review, editing and publication tools in its workspace.

On Windows the `codex:` link opens the app registered for that protocol. If that app is Codex, use the sidebar in ChatGPT Work to open the extension in ChatGPT itself.

Work on the web can expose the sidebar and thread entrypoints through its hosted connector. Classic web chat and Claude Desktop **Chat and Cowork** use the in-conversation card. The local Reader saves default project settings in the current OS profile. Hosted users select the project independently in their session.

### Discover Google projects

Open the Reader or enter `/catalog` in Claude Code. **Available projects** loads automatically using the selected connection. On a local Google connection, it lists active projects visible to your signed-in gcloud account through Cloud Resource Manager. Select a project by name or ID and choose the location for the domain. **More projects** loads the next page. **Refresh projects** checks again after a change of account or permissions. In the editorial workspace, **Select project**, **Open published domains** and the hosting selector for a new domain also discover projects when opened.

To compare the local result, run `gcloud projects list --format="value(projectId)"` on the computer running the plugin. If you need to sign in there, use `gcloud auth login`. Hosted connectors offer their configured projects. A project can be visible before it contains any catalog domains, and publishing requires the domain's own write permissions. [Google Cloud CLI project listing](https://docs.cloud.google.com/sdk/gcloud/reference/projects/list)

[ChatGPT Plugin Extensions and platform support](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#platform-support) · [Claude Code Mods](https://code.claude.com/docs/en/plugins/mods/create)

### Install the Claude Code Mod

Use Claude Code 2.1.287 or newer with Mods enabled. From a terminal, run:

```sh
claude plugin marketplace add gvillarroel/plugins
claude plugin install knowledge-catalog-reader@gvillarroel-plugins
```

For an existing installation, run `claude plugin marketplace update gvillarroel-plugins` followed by `claude plugin update knowledge-catalog-reader@gvillarroel-plugins`. Start a fresh Code session and enter `/catalog`. A Desktop window showing **Get Claude Code** requires Code setup before it can load the Mod. The `.mcpb` installer below supplies the separate Chat connector.

After selecting a domain, choose **Open ontology graph**. Pick **Approved** or **Pending** under **Analysis status**. Desktop Code and VS Code draw the selected concept and its directed, labeled relationships. Pick a relationship to focus its neighboring concept, or move through the concept and relationship pages. In the terminal, the same actions use text with directed arrows.

**Browse records** opens the domain's sources, glossary, taxonomy or context. Choose an approval state, then select a record to read its published value. A domain with pending-only content has an empty approved view. Project, domain, revision and publication identify the data behind each selection.

## Control the open view from chat

Type these requests in the normal conversation box beside the open catalog. An example sequence is **“Show domains in project example-project in us-central1”**, **“Open Harnesses”**, then **“Show the pending glossary for this domain.”** The project example stands for a project you can access. The last request keeps the selected domain and publication. To explore its graph, ask **“Show the approved ontology for this domain.”**

| Host | Where to type | Example |
| --- | --- | --- |
| ChatGPT Desktop Work | Open the Reader or editorial map in the conversation side panel, or expand its card. Use the conversation composer with that panel active. | “Switch the Reader to project example-project in us-central1.” Then “Show the glossary for Harnesses.” |
| Claude Desktop Chat | Open the interactive connector beside the conversation or expand it. Use the Claude message box. | “In the editorial map, show the context for Harnesses.” |
| Claude Code, including Desktop Code | Enter the native Mod command in the Claude prompt. | `/catalog open example-project us-central1 harnesses glossary pending`. For the same publication, `/catalog view ontology approved`. |
| Local Codex chat | Type the installed skill in the conversation. | Reader: `$catalog-open`, `$catalog-project example-project us-central1`, `$catalog-view glossary pending`. Editorial workspace: `$domains-open`, `$domains-project`, `$domains-view context`. |

When the host exposes the active panel to the model, the plugin inspects its selection and changes that specific panel. ChatGPT Desktop offers this through WebMCP on expanded apps. MCP Apps hosts can also call the tools of the active app directly. An inline-only client can return the requested section as another card. A text client returns the scoped records. The result identifies the project or domain so you can check the destination.

In hosts with an MCP prompt picker, select the Reader or the editorial connector, then choose `catalog-open`, `catalog-project` or `catalog-view`. Each connector targets its own interface. View commands read catalog data. Editing or approving a record uses the editorial workflow for the selected domain. [ChatGPT extension specification](https://github.com/openai/mcp-extensions/blob/main/docs/spec.md#webmcp) · [Interactive connectors in Claude](https://support.claude.com/en/articles/13454812-use-interactive-connectors-in-claude)

## Claude Desktop Chat

1. Download the [Reader desktop extension](https://github.com/gvillarroel/plugins/releases/download/knowledge-catalog-reader-v1.17.0/knowledge-catalog-reader.mcpb). For editorial tools, download the [Domains desktop extension](https://github.com/gvillarroel/plugins/releases/download/knowledge-catalog-reader-v1.17.0/knowledge-catalog-domains.mcpb).
2. Open **Settings → Desktop app → Extensions → Manage → Advanced settings → Install Extension…**. In the older settings layout, start at **Settings → Extensions**. Select the downloaded `.mcpb`. Claude Desktop provisions the UV runtime on supported builds. First launch needs network access to the Python packages.
3. Open a new **Chat**, enable the extension in the connector picker, and ask **“Use Knowledge Catalog Reader's open_catalog_reader tool and show its interactive card.”** The initial card opens before Google sign-in.
4. To browse Google, sign in with `gcloud auth login` on the computer running this extension. In the card select **Connection → Google publications**, choose from **Available projects** and enter the **Location**, then select **Browse domains**. Your Google account needs access to the domain's catalog and dataset. In the extension settings you can save defaults or supply the full path to gcloud when the desktop app cannot find it.

If Claude says `open_catalog_reader` is unavailable, open **+ > Connectors** in the chat and look for **Knowledge Catalog Reader**. The Domains tool `list_domains` belongs to a separate extension.

If Reader is missing after installation or a change to `claude_desktop_config.json`, use **File > Exit** on Windows or **Quit Claude** on macOS, relaunch Claude Desktop and open a fresh chat. If Reader is still missing, check its status and logs in **Settings > Desktop app > Extensions > Manage**. When Claude asks to use `open_catalog_reader`, **Allow once** authorizes Claude to call the tool for that request.

For the editorial workspace, enable the Domains extension and ask **“Use the catalog-domains list_domains tool and show the interactive domain map.”** An empty directory is a valid first screen. Select **Open published domains** to prepare a project-scoped request for the Reader. Enable the Reader in that chat to carry out the request.

[Claude Desktop extension settings](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) · [Google access and IAM](../plugins/knowledge-catalog-reader/skills/consume-catalog-domain/references/gcloud.md)

## Local ChatGPT Desktop Work or Codex

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) on the machine that runs the local thread. Check `uv --version` and restart the desktop app after a PATH change. Register this marketplace and install the plugin for your task.

```sh
codex plugin marketplace add gvillarroel/plugins --ref main
codex plugin add knowledge-catalog-reader@gvillarroel-plugins
codex plugin add semantic-curation@gvillarroel-plugins
```

In a **new local thread**, select or mention **Knowledge Catalog Reader** and use the Reader prompt above. The app must expose the MCP tool to the thread. A command-line chat can return the tool result as text.

If you installed an earlier version from GitHub, run `codex plugin marketplace upgrade gvillarroel-plugins` and repeat the two `codex plugin add` commands. Check the installed versions in the command output, then start a new local thread.

## ChatGPT web or Claude web

Connect the chat account to an operator-hosted **HTTPS MCP URL**. A desktop installation is scoped to its computer. The GitHub release contains client installers and server software. The operator supplies the hostname, OAuth registration and Google identity.

| Host | Where to add the deployed endpoint |
| --- | --- |
| ChatGPT | Open **Plugins → + → Add custom MCP server**, enter the external HTTPS `/mcp` URL and choose OAuth. |
| Claude | Open **Customize → Connectors → + Add → Add custom connector**, enter the external HTTPS `/mcp` URL and connect. |

Enable the connection in a new chat and request the Reader or Domains tool that the endpoint serves. Refresh the remote connection after updating its tools. Organization policy can limit who adds or enables a connector.

[Host a Reader](../plugins/knowledge-catalog-reader/skills/consume-catalog-domain/references/hosted-reader.md) · [Host the editorial workspace](../plugins/semantic-curation/skills/knowledge-catalog-curator/references/domain-hosts.md#remote-connectors-for-chatgpt-and-claude) · [OpenAI connection guide](https://developers.openai.com/plugins/deploy/connect-chatgpt) · [Claude remote connectors](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)

## When the chat says it cannot open the UI

| What you see | What to check |
| --- | --- |
| No Knowledge Catalog tool in the chat | Verify the correct package is enabled in this chat. In Claude Desktop, check its extension status. In a local Codex thread, verify `uv` is available to the desktop app. Web chats need their own remote connection. |
| A tool result appears as plain text | Open a fresh conversation in a graphical host that supports MCP Apps, enable the connector, and explicitly ask it to display the interactive card. A terminal is useful for testing the data connection. |
| The Curator map opens with zero domains | This workspace is local to the new installation. Use the Reader for a published Google domain, or restore a workspace from its publication receipt. |
| The Reader opens, but browsing fails | Check the session of the machine running the MCP server with `gcloud auth list`. Verify the resource project, location, IAM access and approval filter. A newly published draft may have only pending records. |

To isolate startup failures from chat rendering, run the release's [desktop check](https://github.com/gvillarroel/plugins/releases/download/knowledge-catalog-reader-v1.17.0/check_catalog_desktop.py) alongside the downloaded extension:

```sh
uv run --python 3.12 check_catalog_desktop.py knowledge-catalog-reader.mcpb
```

The check launches the packaged server in a temporary directory, opens its first tool and retrieves the HTML resource using the MCP protocol. Add `--native-entrypoints` to check the ChatGPT sidebar and conversation tab registrations. Use the SHA-256 digest from the [Reader release](https://github.com/gvillarroel/plugins/releases/tag/knowledge-catalog-reader-v1.17.0) or the [Domains installer](https://github.com/gvillarroel/plugins/releases/download/knowledge-catalog-reader-v1.17.0/knowledge-catalog-domains.mcpb) with `--sha256` to verify the matching download.
