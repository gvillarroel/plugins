---
name: catalog-project
description: Switch the Knowledge Catalog Reader view to a Google Cloud project and optional region.
---

# Switch the Reader project

Use the supplied project ID or number and optional location as arguments to `open_catalog_reader`. With no project supplied, open the Reader home and use **Available projects**. In a text client, call `list_reader_projects` and follow `next_page_token` when the user needs more choices. Keep subsequent domain reads on the chosen project and connection.

In a native Claude Code pane, the corresponding command is `/catalog project PROJECT_ID LOCATION`. For a persistent local ChatGPT default, use the Reader's plugin settings.
