# Operate a site

Use the real repository, region, service and bucket from the target configuration. Confirm the active account. In these Bash examples, set `REPO`, `PROJECT`, `REGION`, `SERVICE` and `BUCKET` explicitly.

```sh
python "$HELPER" status --repo "$REPO"
python "$HELPER" refresh --repo "$REPO"
python "$HELPER" rollback --repo "$REPO" --release run-123456789-1
python "$HELPER" pause --repo "$REPO"
python "$HELPER" resume --repo "$REPO"
```

Choose one operation and append `--apply` when authorized. Status is a live read. A dispatch is asynchronous. Capture the matching run ID, event, main SHA and start time rather than assuming the most recent run is yours. A paused workflow skips publication, including restore requests. Resume permits a later build. It does not dispatch one.

## Verify delivery

```sh
gh run watch "$RUN_ID" --repo "$REPO" --exit-status
gcloud storage cat "gs://$BUCKET/current.json" --project "$PROJECT"
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)'
gcloud run services proxy "$SERVICE" --project "$PROJECT" --region "$REGION" --port 8090
```

Through the authenticated proxy, check `curl -fsSI http://localhost:8090/` in another terminal. Compare the release header to the pointer and the successful workflow summary. Fetch a pinned stylesheet, inspect the rendered source label and timestamp, and confirm a missing path returns 404. Stop the proxy when done. Do not put credentials into a URL or transcript.

| Symptom | First check |
| --- | --- |
| Job skipped | Enabled variable, main ref, workflow state and event filters |
| OIDC denied | Provider path, numeric IDs, workflow ref, publisher impersonation and propagation |
| Build failed | First failing step, source schema, API access, query region, budget and timeouts |
| Upload returned 412 | Concurrent pointer change or duplicate release ID. Re-read the active generation |
| Invocation denied | Caller permission to invoke the service, then service ingress |
| Viewer returned 503 or 502 | Active pointer, bucket name, service identity, object access and upstream status |
| Broken CSS after refresh | Pinned URL, retained bundle, MIME type and exact release prefix |

## Recovery and retirement

For rollback, choose the last known good manifest, confirm its audience and use the restore command. The publisher verifies every recorded object before switching. Verify the header and page again. Pause subsequent refreshes if the restored version must remain active. Fix the source issue before resuming.

For a viewer-only upgrade, use the existing service configuration and build only `viewer/`. Keep the previous revision available. Verify the same active release through the new revision. A site rollback changes the bucket pointer. A viewer rollback changes Cloud Run traffic.

For cleanup, inventory releases and manifests first. Exclude the active ID, in-flight uploads, rollback targets and pinned bundles still in use. Never remove a whole prefix without a reviewed retention scope. For retirement, pause and drain publication, inventory shared resources, retain required data and remove only approved dedicated resources. Check storage, Artifact Registry, Actions and BigQuery costs afterward.
