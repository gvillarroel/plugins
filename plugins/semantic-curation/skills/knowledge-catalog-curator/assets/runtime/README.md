# Knowledge Catalog Curator runtime

This is the self-contained source of Knowledge Catalog Curator 0.18.0, distributed
inside the `knowledge-catalog-curator` skill. Its runtime and interface assets are
packaged together; no previous development checkout is required.

Use the owning skill's installer to copy this source into a separate runtime
directory, install the locked Python dependencies as a wheel, and choose a
separate `.kc` state directory. The installer returns a portable MCP configuration.
It does not register or overwrite an existing Claude installation automatically.

The runtime includes CSV/JSON/document profiling, RDF/SKOS/SHACL validation,
filtered local or native Open Ontologies comparisons, metadata review,
synthetic lineage, the English review interfaces, and Claude plugin commands.
The English domain workspace renders as an MCP App inside Claude and ChatGPT.
Codex and Claude Code can also call its tools. An OAuth-protected HTTP adapter
serves the component to remote MCP Apps clients. The inline Google Cloud control
reads the regional directory with the active gcloud identity or ADC. For each
verified domain member it reads current metadata directly from the Knowledge Catalog
REST API. The tool returns its endpoint and transport. To choose Google's managed
MCP explicitly, use `google_mcp_entry` with `transport="managed_mcp"`. An explicitly permitted project and location can also
create a Google DataDomain and track the returned long-running operation.
With `KC_GOOGLE_AUTH=gcloud`, catalog inventory, lineage, reviewed publication
and BigQuery snapshot operations use the operator's Google Cloud CLI profile.
Use `kc domains --help` for the workspace CLI and
`python -I -m knowledge_catalog.domain_server --help` for its transports.
Run `kc domains linked-demo` to populate the shared panel with the synthetic
Customers domain and its After-sales service child. Repeating the command preserves edits.
Use `kc domains report DOMAIN_ID --output FILE.pdf` to export the selected domain's report with its ontology graph, class definitions and source references.
Use the read-only MCP tool `read_domain_quality` to check catalog term definitions and quotations against their original document versions. Its overview distinguishes catalog class records, glossary entries and taxonomy subtypes from each topic's concepts, type relations and editorial groups. Pass the returned domain revision when paging through the records. The same tool is available through `kc domains call read_domain_quality --json arguments.json`.
Open **Source ontologies → Specimen checks** to inspect a topic's expected outcomes, observations and citations.
The main ontology graph and the opening report atlas use the reviewed, reusable schema. The catalogued graph contains
the full source-backed vocabulary, including product-specific terms. Use `schema_validation` before and after a correction.
Run `kc-check-schema TOPIC.zip` to compare the exported ontology with the approved concepts and relationships.
The command exits with 0 for a passing schema, 1 for a failure and 2 for a missing review or invalid archive.
Run `kc-check-specimens TOPIC.zip` to replay the archived cases offline from the exported Turtle. Use
`--cases FILE.json` to supply an independent suite for the same domain and topic. Exit codes are 0 for a
passing suite, 1 for failed or unresolved checks and 2 for an untested suite or invalid input.
The Harnesses example includes independent RDF questions, editorial vocabulary questions and scoped passage judgments in `examples/harnesses-competency-cases.json`, `examples/harnesses-vocabulary-cases.json` and `examples/harnesses-passage-judgments.json`. The editable skills `kc-extract-ontologies` and `kc-curate-semantic-model` contain their offline runners. Author separate questions and passage judgments for a different domain.
The report embeds Open Sans from the Open Sans Project. Its license is included with the font files.
The official Open Ontologies 2.1.0 executable is downloaded separately and
verified against pinned SHA-256 hashes; no native executable or model weights
are included in this source bundle.

For runtime maintenance after installation:

```sh
uv sync --locked --extra dev
uv run pytest
uv run ruff check .
```

Build the bundled MCP Apps bridge, when changing its source, with
`npm ci --ignore-scripts` followed by `npm run build` in `web/`. Preserve the
adjacent third-party license notices. The core Python package includes the
compiled bridge, so normal installation requires no npm build.

See [SECURITY.md](SECURITY.md) for local-state, credential, human-approval,
publication, document, and lineage limits. Writes are disabled by default.
