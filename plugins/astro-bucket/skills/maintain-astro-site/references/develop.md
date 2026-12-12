# Develop and configure

## Templates and providers

Start with the existing page, component props and a fixture. Preserve the current working behavior while making the requested change.

- To add a layout, create a component in `src/templates/`, register the choice in the Astro page and extend the verifier and CI build matrix. Keep the same data contract across templates. Keep page links root-relative and let Astro generate pinned bundle URLs.
- To add a source, normalize only approved fields, cap rows, bytes and wait time, and test malformed input, timeouts, empty responses and access errors. Fail before publication. For a new domain, adapt the schema, fixtures, rendered assertions and docs together.
- GitHub mode uses public `owner/repository` names. The repository variable `SITE_REPOSITORIES` maps to `GITHUB_REPOSITORIES` in the build. Avoid variable names starting with the reserved GitHub prefix.
- BigQuery mode uses `BIGQUERY_PROJECT`, `BIGQUERY_TABLE=dataset.table` and `BIGQUERY_LOCATION`. Grant job creation only on the query project, and read access on a reviewed table or authorized view to the publisher. Set a billed-byte cap, validate SQL identifiers and parameterize values. A result limit alone does not control query cost. Test using fake rows before an approved live query.

Run `npm run validate` with the demo source and each affected template. Check headings, real links, empty states, keyboard controls, text escaping and narrow screens. In Bash, use `RELEASE_ID=smoke-1 npm run validate` and `(cd viewer && TEST_RELEASE_ID=smoke-1 go test -count=1 ./...)` for the release route check. Rebuild without a release ID before local preview. For dependency updates, verify supported Node and Go versions, lockfile platform entries and pinned action SHAs.

## Change repository variables

The following examples print plans. Apply only the desired change. Append `--apply` for an authorized write. Check the destination and previously configured nonsecret values first. The helper makes separate writes and sets the source last. For multi-variable changes on a live site, pause scheduled publication first, let an in-progress run finish, verify all writes, then restore the prior enabled state. On failure, check what changed before retrying.

```sh
python "$HELPER" configure --repo "$REPO" --title "Platform activity" --template directory
python "$HELPER" configure --repo "$REPO" --source github --repositories withastro/astro,vitejs/vite
python "$HELPER" configure --repo "$REPO" --source bigquery --project example-project --table radar.projects --location US
```

A variable change takes effect on the next run. For a requested immediate refresh, dispatch after checking publication is enabled. The helper supports the two original layouts. For a newly registered layout, verify the new name in main and set `SITE_TEMPLATE` using the provider's repository variable interface.

## Change the schedule

Edit only the intended cron expression under `on.schedule` in `.github/workflows/refresh.yml`. Confirm the requested time zone, including daylight saving behavior. The starter uses UTC. For example, `17 */6 * * *` runs four times a day and `17 */3 * * *` runs eight times. Estimate the impact on Actions minutes, storage and query spend. Preserve workflow dispatch, main checks, concurrency and OIDC settings. Validate YAML and inspect the diff. The scheduled workflow runs from the default branch. A relevant push can also publish immediately.
