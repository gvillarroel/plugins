# Gemini Enterprise A2UI and A2A

Reviewed December 11, 2026. Gemini Enterprise renders the basic catalog
(called standard in v0.8) on A2UI v0.8 and v0.9 with built-in styling.
Material components require v0.9. Check rendering in the target app.
[Registration](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/register-and-manage-an-a2ui-agent),
[component reference](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/a2ui-component-gallery-reference).

## Pin the host contract

A2UI describes the interface and A2A carries agent messages. An MCP tool result,
HTML resource, or Gemini model API does not establish a Gemini Enterprise
renderer. Choose the documented host catalog, inspect its schema and component
properties, and use stable surface/component IDs. Host-owned styling does not
promise arbitrary CSS, Node access, or insertion into host chrome.

For the bundled v0.9 starter, send `version:"v0.9"` envelopes with
`createSurface`, `updateComponents`, and `updateDataModel`. Use `deleteSurface`
when closing the surface. The root component is `root`. Keep component IDs
unique within a surface and ensure child references resolve. Data bindings
refer to paths in that surface's model. The starter is an original read-only
panel using documented MaterialCard/MaterialColumn/MaterialText components.
It is not a complete A2A server or an action-handler example.

Use the [Google agent card example](https://docs.cloud.google.com/gemini/enterprise/docs/a2ui-agents/tutorial-host-agent-cloud-run)
for the v0.9 starter. Its `capabilities.extensions[]` entry uses
`https://a2ui.org/a2a-extension/a2ui/v0.9`. Include the same catalog ID in
`params.supportedCatalogIds` and `createSurface.catalogId`. The sample uses
`https://www.gstatic.com/vertexaisearch/a2ui/v0_9/gemini_enterprise_composite_catalog.json`.

The upstream [v0.9.1 specification](https://a2ui.org/specification/v0.9.1-a2ui/)
retains v0.9 wire examples, but its [A2A extension](https://a2ui.org/specification/v0.9.1-a2ui-extension-specification/)
has a different URI and [capability key](https://a2ui.org/specification/v0.9.1-evolution-guide/).
Keep Google's v0.9 negotiation intact. A redirect or newer upstream release
does not establish host support for v0.9.1 or v1.0.

For richer controls, take properties from the selected catalog schema.
A bound input or filter choice does not automatically run a server action.
Inspect the matching SDK for the action envelope. Check the task ID, user
permissions and current revision before committing. Test draft recovery
after errors, cancellation without writes and rejection of stale responses.

## Validate in layers

1. For the bundled v0.9 profile, run the message checker. It checks operation
   shape, surface lifecycle and explicit model update paths and values. Each
   component batch must include `root`, unique IDs and resolved, acyclic
   `child` or `children` references. Check root reachability separately.
   Use version-specific validation for v0.8 or incremental streams.
2. Validate the actual envelope and component properties with pinned official
   JSON schemas and catalogs. Record the source, version and digest. Bind
   the relative `catalog.json` reference locally to the selected catalog's
   component and function unions. Preserve the official base URIs for common
   types. Fetching the placeholder as a public URL can return 404. Report
   any theme semantics excluded by a validation adapter.
   For separate [v0.9.1 schema checks](https://a2ui.org/specification/v0.9.1/schemas/),
   bind the catalog under both `v0_9` and `v0_9_1` as documented because
   common types retain their older base URI.
3. Exercise A2A discovery, extension/catalog negotiation, streamed UI, action
   dispatch, plain-text fallback, cancellation, error, and reconnect using the
   real SDK. Keep arbitrary SDK versions separate from host compatibility.
4. After authorized deployment/admin registration, check actual Gemini
   Enterprise component paint, keyboard, state updates, catalog styling, and
   actions. A local renderer or JSON stream does not establish this result.
