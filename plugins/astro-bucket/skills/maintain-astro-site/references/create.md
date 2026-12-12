# Create a site

Use the current Astro Bucket starter from a trusted checkout or an extracted project archive. Look for an existing `astro-bucket-poc` in the working environment or the user's GitHub account. Use the authorized repository's actual owner. If cloning from GitHub, clone into a fresh directory and record the reviewed commit. Avoid copying a customized production site as the default starter.

## Local project

The helper copies a fixed set of 36 starter paths, preserves the lockfile dependency graph, updates the npm project name and initializes a new Git history on main. It refuses an existing destination and linked starter files. Inspect those paths for site-specific content or credentials first. It does not copy unlisted files, including new adapters. If a derived starter depends on additional files, review those separately.

```sh
python "$HELPER" inspect "$STARTER"
python "$HELPER" init product-radar --starter "$STARTER"
cd product-radar
git status --short
npm ci
npm run validate
python -m unittest discover -s tests -p 'test_*.py'
(cd viewer && go test ./... && go vet ./...)
```

If no trusted starter is available, build the same contract in a fresh directory. Use a minimal static Astro installation and commit its lockfile. Create a fixture-backed page with the user’s template before adding cloud access. Use the project layout below. Test each stage locally, including failed uploads and a restore.

| File | Contract |
| --- | --- |
| `src/pages/index.astro`, `src/templates/` | Load one normalized snapshot in frontmatter and choose a template |
| `src/data/index.mjs` | Provide an offline fixture and explicit provider modes. Reject partial or empty results |
| `astro.config.mjs` | Static directory output, `build.assetsPrefix` set to `/releases/<id>` in published builds |
| `scripts/verify.mjs`, `scripts/publish.mjs` | Check output, create release files conditionally, record checksums and swap the pointer last |
| `.github/workflows/ci.yml` | Exercise fixtures and the viewer on pull requests with read-only permissions |
| `.github/workflows/refresh.yml` | Use dispatch and schedule on main, concurrency control and short-lived credentials. Accept a validated rollback ID |
| `viewer/` | Minimal HTTP container on `PORT` using a read-only service identity. Resolve HTML from the current release, pin bundles, reject traversal and hide metadata |
| `scripts/bootstrap.py` | Show the plan offline and provision only explicitly scoped resources on apply |

## Repository and cloud

1. Review the initial diff including workflows. Set the site name, branding and defaults. Commit only intended files. When authorized to create a new private repository, use `gh repo create OWNER/NAME --private --source . --remote origin --push` from a clean project with no existing origin. If a remote exists, verify its identity and history first. Never force-push. Verify the remote SHA and CI conclusion.
2. Review `docs/deployment.md`. Select project, region, service name and audience. Run `python scripts/bootstrap.py --project PROJECT --repo OWNER/NAME --region REGION --name SERVICE`. Inspect the printed commands and expected ongoing costs. Replace every uppercase placeholder.
3. Once creation is authorized, repeat with `--apply`. The starter provisions a new dedicated bucket with public access prevention, scoped accounts, an OIDC provider bound to numeric repository and owner IDs, main and the refresh workflow, and the private viewer. It sets Actions variables and requests the first build. For an existing installation, reconcile differences instead of rerunning create-only steps.
4. Confirm the first release through the service. For public display, verify that the content and audience are approved before changing viewer invocation. Keep the bucket private. Avoid publishing sensitive data even to an internal audience without verifying who can read it.

Useful references include [Astro configuration](https://docs.astro.build/en/reference/configuration-reference/), [GitHub federation](https://cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines) and [Cloud Run source deployment](https://cloud.google.com/run/docs/deploying-source-code).
