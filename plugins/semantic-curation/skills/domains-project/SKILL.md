---
name: domains-project
description: Switch the editorial domain map to a hosting Google Cloud project and optional location.
---

# Switch the editorial map project

Use `navigate_curator_view` on the active editorial panel, with view `directory` and the supplied project and location. With no project, use view `projects`. When panel tools are unavailable, call `list_domains` with the supplied scope and display the returned map. Treat this command as a view filter. A change to a domain's registered home is a separate operation.

The project selector discovers local Google projects automatically. In a text client, call `list_catalog_projects` and use its continuation token for more choices. For a remote connector, describe the administrator-configured project list accurately.
