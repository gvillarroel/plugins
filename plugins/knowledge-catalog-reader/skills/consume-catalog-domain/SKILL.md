---
name: consume-catalog-domain
description: Find where to consume content from a named Knowledge Catalog domain. Resolve references, retrieve approved or explicitly requested pending records, and identify the scoped Google resources and original evidence.
---

# Consume a catalog domain

When asked to change what is on screen, use the [chat navigation skill](../catalog-view/SKILL.md) on the active panel. For a request to open the UI or check a new installation, use `open_catalog_reader`. It opens the Reader before connecting to a data source. Choose **Google publications**, the hosting project and region, then **Browse domains** for shared cloud data. **Configured connection** uses the existing workspace or remote settings. In a text client, pass `connection="google"` to `find_catalog_domains` for the same direct read, then carry `connection="google"` alongside the returned tool arguments on subsequent reads.

Use the Knowledge Catalog Reader tools in this conversation. Start with the domain reference the user supplied. A domain ID, `@domain-id`, a `kc-domain://catalog/domain-id` reference or an exact title can identify the domain. Preserve an explicitly named hosting project.

1. If the user knows the domain, call `get_domain_consumption` with its reference. For a discovery question or a partial name, call `find_catalog_domains` with the search text and optional project. If multiple domains share a title, show their IDs and hosting projects and let the user choose.
2. Use the default approved view for consumption. Request `status="pending"` for proposed content and `kind="context"` for context items. When the user requires Google provenance, set `origin="google"`. For an explicit workspace read use `origin="workspace"`. Supply a revision when the user pins one and use the returned `next_page` call to continue with the same version and filters.
3. Identify the resolved domain, hosting project and region, returned revision, approval state and record count. For a verified Google snapshot, give the exact catalog resource and BigQuery table returned by the tool. Include the domain, revision and approval filters when sharing a read. If only the workspace is available, label the result as local.
4. For provenance, follow `read_citation` with its returned scope and index. The default points to the first quotation that can be checked when one exists. Select a different zero-based index when another source supports the specific claim. Keep the original order, including URLs and document headers. Only describe a quotation as verified when `document_passage.state` is `verified`. Cite its source title or ID, locator and the origins of the quotation and capture. A Google record may have been checked against a workspace copy.

Read the surrounding excerpt for conditions, exceptions and negations. If `quote_truncated` is true or the sentence is incomplete, use `read_document` with the same citation index and start near `quote_offset`. For missing, ambiguous or mismatched evidence, name the limitation and check other relevant citations before drawing a conclusion. Distinguish an empty approved result from a record with unavailable evidence.

Use the full reference returned by discovery to distinguish identically named domains across projects and regions. A `native_domain` result identifies a Google data domain and its assigned resources. Show the returned editorial status. If `complete` is false, disclose which requested scope was unavailable before treating an empty result as absence. Configure direct REST access with the [gcloud and IAM guide](references/gcloud.md).

An example request is “Where can I consume the approved context of `@knowledge-catalog`, and which sources support it?” Present the consumption route first, followed by source references relevant to the question.

For a question about the newest Google publication, read `available_revisions` from the chosen home. Report the latest visible revision and any `partial` coverage. The native card's **Publication revision** selector opens a historical revision in the same project and region. Follow the returned action arguments, including `expected_publication`, when paging, changing approval filters or opening a record. If the publication changed, read the domain again before selecting its replacement.

When sharing one physical Google publication with a reader who has access only to that entry group and dataset, include the returned `snapshot_reference`. Pass it unchanged as `reference` on subsequent gcloud reads. It fixes the domain, project, location and revision. The recipient can request approved or pending content using their own Google credentials.

For a third-party client, return the verified table, location and typed `query_parameters` from the BigQuery target. The [BigQuery examples](references/query-bigquery.md) show how to run that exact page with the CLI, Python or REST.

For the actual meaning of a published concept, glossary entry, relation or context item, follow the row's `read_record` call and use its `value`. Report a deletion or retained digest using the returned `value_state`. To read a source beyond the quoted witness, follow `read_document` and its continuations. Character offsets count Unicode code points. Preserve the cited record version on each page.

A hosted ChatGPT or Claude connection uses OAuth on the Reader's HTTPS endpoint. [Hosted setup](references/hosted-reader.md)

For a diagram, request `kind="analysis"` in the chosen editorial state. Follow the matching topic's `read_graph` call. Keep the returned analysis record digest and table with the graph. A node represents a reviewed class and a directed edge represents an assertion supported by the source analysis. The state of the analysis describes the graph as a whole. Read a concept's own record when the question concerns approval of that concept. If a graph is unavailable, give its returned reason.

For an inventory question, use `list_catalog_assets` with the fully qualified domain reference and revision. A native domain can return bindings. For an editorial publication, return the actual table identifiers and their approval semantics. Share the exact metadata or console link for the intended table.

For category or approval totals, call `get_catalog_counts` once per fully qualified domain and keep each result under its own project, location and revision. `definitions` and `context` count flags on editorial records and can overlap categories. `pending` counts proposals, including replacements and deletions. `after_acceptance` counts the records that would exist after applying those proposals. To explain any figure, read that category and approval state from the same snapshot. A graph's concept and relationship counts come from the analysis record's `read_graph` call.
