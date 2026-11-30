---
name: catalog-view
description: Change the open Knowledge Catalog Reader panel from the conversation. Show a domain, approval filter, glossary, taxonomy, context, inventory or ontology graph.
---

# Navigate the Reader from chat

Treat the message in the host's conversation as the command. For example, “Show the pending glossary for Harnesses here” means to show matching records in the open Reader.

1. If the host offers `inspect_reader_view`, read the current project, publication, domain and filters. Use `navigate_reader_view` in the same document. For the example, use view `records`, kind `glossary`, and status `pending`. Retain the current reference when the user says “this domain”. When a reference names a different project or region, use view `directory` to switch to that scope first. Resolve the exact domain reference there. If several publications match, present those choices.
2. In a Claude Code session with the Reader Mod, use its registered `navigate_catalog` tool. The user can also type `/catalog view glossary pending` in the conversation. Use the tool receipt to describe the visible section.
3. In a host offering only server tools, use the scoped MCP read with its interactive result. For records use `get_domain_consumption`; for counts use `get_catalog_counts`; for assets use `list_catalog_assets`. For an ontology graph select an analysis record and follow its `read_graph` action. Describe a new card as a new result. Report an in-place change only after a successful panel action.

A request to show pending items is a read. Editing, approving or publishing content uses the editorial workflow and the user's requested domain.
