---
name: catalog-project
description: Switch the Knowledge Catalog Reader view to a Google Cloud project and optional region.
---

# Switch the Reader project

When the conversation exposes `navigate_reader_view`, use view `directory` with the supplied project and optional location to update that panel. With no project, use view `projects`. For a host with server tools only, pass the supplied project ID or number and optional location to `open_catalog_reader`. With no project supplied, open the Reader home and use **Available projects**. In a text client, call `list_reader_projects` and follow `next_page_token` when the user needs more choices. Keep subsequent domain reads on the chosen project and connection.

In a native Claude Code pane, the corresponding command is `/catalog project PROJECT_ID LOCATION`. For a persistent local ChatGPT default, use the Reader's plugin settings.
