# How a Google publication becomes visible

An editorial domain has a hosting project and location. Each publication pins a domain revision, the physical Google resources that hold it and the content digests. Approval belongs to individual editorial records. A complete publication can contain pending definitions, proposed removals and approved values.

## The completion marker

A completion marker identifies a completed domain snapshot. Curator 1.47 writes the marker as the last cloud write, after it verifies the exported tables and any requested native catalog entries. It creates an empty BigQuery table named `publication_receipt_v1` in the revision dataset and reads its metadata back. Its table description holds the publication manifest.

The publication manifest records the domain ID, project, location, revision, dataset identity, catalog scope, expected row counts and content digests. The manifest includes the confirmation digest for the publication plan. Curator verifies the saved metadata against the planned snapshot before recording the receipt in the editorial workspace.

## What the Reader can establish

Reader 1.9 checks the completion marker before listing a revision advertised with the `kc_completion=v1` label. It reads BigQuery table metadata through `tables.get`. This check runs without a SQL query job. The publishing identity needs permission to create the marker table, and the reading identity needs permission to get its metadata. [Google tables.insert](https://cloud.google.com/bigquery/docs/reference/rest/v2/tables/insert) · [Google tables.get](https://cloud.google.com/bigquery/docs/reference/rest/v2/tables/get)

An interrupted upload can leave a dataset or a catalog entry group visible before the marker exists. A missing, inaccessible or inconsistent marker produces a diagnostic for that publication. The directory can still show a previously completed revision or a healthy neighboring domain. A missing marker and permission denied describe different observations.

Older publications can have verified editorial content and no completion marker. The Reader identifies their protocol as `legacy_unmarked`. Their existing revision and physical references remain usable. A later publication can use the new protocol in the same domain.

## Verifying a result from chat

Open the fully qualified domain reference, choose a revision and inspect its publication identity. Keep the selected publication fingerprint when opening a record, a graph or the next results page. The selection includes the hosting project and location, so a domain with the same display name in another project stays distinct.

When a workspace edit follows a successful Google save, compare the local revision with the registered Google revision. Checking the saved publication verifies the last Google result. A new revision requires its own plan, confirmation and final marker.
