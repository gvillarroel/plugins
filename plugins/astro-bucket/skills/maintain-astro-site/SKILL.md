---
name: maintain-astro-site
description: Create, configure, evolve and troubleshoot static Astro sites built by GitHub Actions from GitHub or BigQuery, published to private Google Cloud Storage and served by Cloud Run. Use for Astro Bucket project scaffolding, repository setup, data connectors, templates, scheduled refreshes, publication, rollback, costs, access or retirement.
---

# Maintain an Astro site

Work in the requested site repository. Use the installed [site helper](scripts/site.py) with Python 3.11+. Set `HELPER` to the absolute path of that script. Keep commands, source, interface copy and documentation in English unless the project requires another language. Answer in the user's language.

## Identify the target

1. Inspect project instructions, working tree, origin, default branch, package manager and CI. Preserve local edits. Use the provider connection to check the intended owner and visibility before creating a remote.
2. Run `python "$HELPER" inspect .` for a compatible starter. If it reports differences, inspect the actual files and adapt the instructions. A custom site can use other paths. Never overwrite it with the starter.
3. Distinguish local edits, remote repository changes, cloud provisioning and audience changes. Use already granted scope. Confirm unresolved project, billing or access decisions before applying changes that depend on them. Continue local work while those decisions are pending.

## Choose the operation

- **Create a site or a repository.** Follow [creation and provisioning](references/create.md). Initialize from a reviewed starter, customize the template, test, publish the requested repository and configure keyless access. Keep the site private by default.
- **Change a template, provider or build cadence.** Follow [development and configuration](references/develop.md). Preserve build-time data access and the release URL contract. Test source failures, responsive layout and ordinary navigation.
- **Publish, diagnose, roll back or retire.** Follow [operations](references/operate.md). Check the desired commit, workflow, active release and HTTP response independently. A green health endpoint alone proves only process health.

Run the work the user requested. Use the helper's offline plans to check scope. Its remote mutation commands execute with `--apply`. The `status` command is read-only. The `init` command creates a local project immediately. Never store tokens, local tool configuration or source exports in a starter.

## Preserve the architecture

- Only the build reads GitHub and BigQuery. Render a validated projection using escaped Astro expressions. Keep credentials and raw provider responses out of HTML, scripts, hosted assets and logs.
- Upload to a unique release prefix. Check objects before changing the active pointer with a generation precondition. Preserve rollback targets and pinned bundles for clients with old HTML.
- Keep Cloud Run read-only on one private bucket. Redeploy only for viewer or service changes. Keep the build identity distinct from the runtime identity.
- Use the repository's existing tests plus a representative rendered page. Record which checks used fixtures and which reached live services. Report the changed repository and revision, release ID, audience, service link, schedule and pending actions only as applicable. Never turn a plan, skipped job or local preview into a deployment claim.
