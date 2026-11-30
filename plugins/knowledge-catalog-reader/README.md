# Knowledge Catalog Reader

Ask “Where can I consume the approved context of `@knowledge-catalog`?” in a local Codex, ChatGPT Desktop Work or Claude conversation. The plugin resolves the domain against your connected catalog and answers with the resource to read, its revision and approval filter, and available source evidence. The assistant uses two read-only tools.

| Tool | Use |
| --- | --- |
| `find_catalog_domains` | Find domain IDs by search text and optional hosting project. |
| `get_domain_consumption` | Resolve a reference and retrieve the scoped consumption route and matching records. |

## Install

Install `uv` on the machine running the reader. For a local catalog, install Semantic Curation 1.37.0 or later and use the same Google credentials and workspace as the curator. A configured remote catalog can also supply the reader's data.

### Codex and ChatGPT Desktop Work

```sh
codex plugin marketplace add gvillarroel/plugins --ref main
codex plugin add semantic-curation@gvillarroel-plugins
codex plugin add knowledge-catalog-reader@gvillarroel-plugins
```

Enable **Knowledge Catalog Reader** in a local thread and ask your question. The tool results appear in the conversation.

### Claude Code

```sh
claude plugin marketplace add gvillarroel/plugins
claude plugin install semantic-curation@gvillarroel-plugins
claude plugin install knowledge-catalog-reader@gvillarroel-plugins
```

### Claude Desktop

From the repository root, build the extension and open the resulting `.mcpb` file in Claude Desktop.

```sh
python plugins/knowledge-catalog-reader/scripts/package_desktop.py ./knowledge-catalog-reader.mcpb
```

For a manual installation, add the following member to `mcpServers` in Claude Desktop's configuration. Replace the example paths with the absolute paths to the installed reader. Use the full path to `uv` if the desktop app has a different PATH. Reload Claude Desktop after saving.

```json
{
  "knowledge-catalog-reader": {
    "command": "uv",
    "args": [
      "run", "--isolated", "--locked", "--no-dev", "--python", "3.12",
      "--project", "/absolute/path/to/knowledge-catalog-reader/server",
      "python", "/absolute/path/to/knowledge-catalog-reader/server/main.py"
    ]
  }
}
```

## Choose the upstream catalog

| Setting | Use |
| --- | --- |
| `KC_HOME` | Absolute path to the curator's workspace for local reads. The default is `~/.knowledge-catalog-curator`. |
| `KC_READER_PLUGIN_ROOT` | Absolute path to an installed Semantic Curation plugin. Set this to choose a specific installation or when automatic discovery cannot locate it. |
| `KC_READER_MCP_URL` | HTTPS URL of an existing Knowledge Catalog Domains MCP server. This directs the local reader to that remote catalog. |
| `KC_READER_MCP_TOKEN` | Access token for a remote catalog requiring bearer authentication. Set it in the reader process environment. |

## Consume one domain

Use a stable reference such as `knowledge-catalog`, `@knowledge-catalog` or `kc-domain://catalog/knowledge-catalog`. Hosts supporting domain mentions can offer matching domains as you type. Exact titles are also accepted. Supply the hosting project when a title occurs in multiple projects. A client can issue this MCP tool call directly.

```json
{
  "name": "get_domain_consumption",
  "arguments": {
    "reference": "kc-domain://catalog/knowledge-catalog",
    "kind": "context",
    "status": "approved",
    "limit": 10
  }
}
```

For a verified cloud snapshot, use the Google catalog resource and BigQuery table in `targets`. The parameterized query scopes reads to the domain ID, revision and approval state. Use `kind="source"` to list original sources. When another page is available, repeat the reader call in `next_page`. It preserves the domain, origin, revision and filters.

By default the reader uses the latest verified Google revision. A domain with no registered Google snapshot can return a labeled workspace result. Use `origin="google"` to require a verified cloud snapshot or `origin="workspace"` to read the editorial workspace at its current revision. A request for an unavailable cloud revision or a failed cloud verification returns an error. An empty approved page may coexist with pending proposals. Request those separately with `status="pending"`.
