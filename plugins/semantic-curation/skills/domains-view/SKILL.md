---
name: domains-view
description: Navigate the active Knowledge Catalog editorial map from the ChatGPT or Claude conversation. Select a project, domain, section or ontology graph in that panel.
---

# Navigate the editorial map from chat

For “Show the Harnesses ontology here”, inspect the active selection with `inspect_curator_view` when the host exposes it. Use `navigate_curator_view` with the selected domain ID and the requested view. Available targets include sources, glossary, taxonomy, context, evaluations and the ontology graph. Use an optional topic and concept for a graph focus. Read the tool result before describing what is displayed.

For “Switch to project example-project in us-central1”, send that project and location with view `directory`. Use view `projects` to show choices. Changing the directory is a view operation. A domain retains its registered Google home.

When no active panel tool is exposed, use `list_domains` to render a scoped directory or `open_domain` for the requested domain and section in the conversation. Resolve the destination using this conversation's project, region and domain ID. Report a new card as a new result.
