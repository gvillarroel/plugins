---
name: domains-project
description: Switch the editorial domain map to a hosting Google Cloud project and optional location.
---

# Switch the editorial map project

Call `list_domains` with the supplied project and, when given, location. Display the returned domain map. If the user omits both, open the directory and show the `/project` selector. Treat this command as a view filter. A change to a domain's registered home is a separate operation.
