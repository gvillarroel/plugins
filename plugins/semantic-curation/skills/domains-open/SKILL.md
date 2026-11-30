---
name: domains-open
description: Open the editorial domain map in a ChatGPT extension or the current conversation.
---

# Open the editorial map

When the user asks for the native ChatGPT workspace, use the **Knowledge Catalog domains** entry in the app sidebar or the conversation's side panel. Its desktop entrypoint is `codex://plugins/semantic-curation@gvillarroel-plugins/app/list_domains`. Report the placement only when observed. For the read-only native Claude Code Mod, use Knowledge Catalog Reader's `/catalog` in a Code session.

For an existing map, inspect its selection with `inspect_curator_view` when available and navigate via `$domains-view`. For the initial in-conversation editorial map, call `list_domains` and display the returned MCP App. An empty result opens the first-run workspace. The user can select **Open published domains** to browse a Google publication through Reader.
