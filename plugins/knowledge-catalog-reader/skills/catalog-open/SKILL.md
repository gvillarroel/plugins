---
name: catalog-open
description: Open Knowledge Catalog Reader in ChatGPT's sidebar, conversation panel or inline chat.
---

# Open Knowledge Catalog Reader

If the conversation already exposes `inspect_reader_view`, inspect that Reader and use `$catalog-view` for navigation. To open the Reader for the first time in chat, call `open_catalog_reader` with no arguments and show the returned MCP App. Its first screen works before Google sign-in.

For an explicit request for the native ChatGPT sidebar, direct the user to **Open Knowledge Catalog Reader** in ChatGPT's plugin navigation. For a side panel, use the same entry in the conversation's content tabs. On a desktop with the `gvillarroel-plugins` marketplace installed, the Reader's global entrypoint is `codex://plugins/knowledge-catalog-reader@gvillarroel-plugins/app/open_catalog_reader`. Only report the panel as opened after observing the requested placement.

For persistent defaults in a local ChatGPT plugin, open the Reader's plugin settings and choose **Default Google Cloud project** and **Default Google Cloud location**. For the current conversation, use `$catalog-project`.

For a native Claude Mod, use `/catalog` in Claude Code, including the Code tab of Claude Desktop. To open directly on a Google home, use `/catalog project PROJECT_ID LOCATION` in that prompt. The Chat/Cowork MCPB provides the in-conversation card.
