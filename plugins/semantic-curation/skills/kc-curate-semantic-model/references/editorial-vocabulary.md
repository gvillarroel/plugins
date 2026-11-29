# Review the glossary and taxonomy

Use a revision-pinned domain inventory with its source documents. A glossary entry answers what a term means. A taxonomy groups comparable classes or classifies a particular observation along an explicit axis. An ontology also represents relations such as execution, routing or delegation.

## From reader questions to editorial records

When narrowing a comparison claim, follow the original evidence into the source ontology, its alignment, the specimen case and the catalog record. Test independently whether a broader taxonomy link still describes class membership. The normal editor preserves an omitted field. To remove a prior assessment, supply `assessment: null`. To detach a prior parent, supply both `relation: null` and `target_id: null`. Open the resulting taxonomy and specimen comparison and verify a different subject as a control.

Before defining sibling values, identify the unit that receives one value. For MCP declaration scope, the unit can be one saved, named configuration entry or override, in its source file and client loading mode. The same name can occur in a project file, a user file and an in-memory registry. A project override can inherit connection details from the user-level entry. Classify each saved record before resolving duplicates. Check a pair with the same endpoint and different configuration locations. Check another where the same server appears on screen while disabled.

An axis can have a documented boundary. In the case suite, `"axes":{"transport":[]}` expects an unknown value. `"axes":{"transport":{"disposition":"outside_axis"}}` expects a reviewed exclusion. The latter requires a separate finding with the same specimen, surface, source ID, hash, locator, operation scope and `axis_id`, plus `disposition: "outside_axis"`, a verbatim `quote` and a `rationale` explaining why the unit is inapplicable. Omit `value_id` on that finding. A warehouse lot that never moved can be outside a transport-mode axis. A shipment known to have moved can have an unknown mode. If a value and an exclusion are assigned to the same operation, review both citations before accepting its classification.

For a placement question, name the two things being compared and the level
of the comparison. A tool can run on another host from the user's laptop
while sharing a host with its agent worker. The source must identify both
ends for the specified operation. A loopback model endpoint identifies a
network address. It leaves the worker–tool comparison unanswered.

Describe the axis as an editorial question. Cite a scoped example for each
supported answer and test a passage that leaves one of the two ends unknown.
This preserves the distinction between a documented configuration and an
assertion about every deployment of a product.

1. Write a question an intended reader should be able to answer. Identify the thing being classified and the evidence unit, such as a task, deployment or model request. Distinguish the place an operation happens, who operates it and how the request reaches it.
2. Inspect all existing records, including their stable IDs, parent relations, subtypes, definitions and pinned quotations. Trace what actually appears in the report. A topic, a presentation group and an editorial classification can use the same label while having different meanings.
3. Define each glossary term by its role and distinguishing characteristic. Check it against the complete passage. Keep named examples and version restrictions with the cited specimen. Check collisions between terms with the same preferred label and between similar labels used for different things. A decision can retain both terms or recognize them as aliases.
4. For each classification axis, describe a single decision about one kind of thing. Give sibling values definitions at the same level of abstraction. A part, example, attribute, mechanism or comparison result needs its own relation or record type. Preserve previously reviewed identifiers when revising a definition. Unknown means that the available passage did not determine a value.
5. Author independent examples covering a supported choice, an alternative choice, an unjudged axis and a different surface or specimen that uses the same document. Record each judgment against its quotation, document hash and scope. Do not propagate a finding merely because its product, source or parent category matches.
6. Preview the changes and check citations, links and the questions on a copy. Contrast the reports generated from the old and proposed domain inventories. Verify that glossary lookups resolve to the intended preferred concepts, that the comparison axes are visible and that example products remain in their own section.

## Replay the questions

Run `scripts/check_vocabulary_cases.py` against four UTF-8 JSON inputs. Ordinary passage checks use Python's standard library. Optional Markdown table checks use `markdown-it-py`.

```console
python scripts/check_vocabulary_cases.py --snapshot domain.json --documents captures.json --judgments reviewed-observations.json --cases competency-cases.json
```

- The snapshot is a Knowledge Catalog report snapshot with `domain` and `items`. Each taxonomy value has a `broader` evidence link to its axis. Glossary entries have their own preferred labels, definitions and pinned evidence.
- The documents list contains `domain_id`, `source_id`, `sha256` and ordered `passages` with `locator` and `text`. The SHA-256 covers the passage texts joined with two newline characters. A source must belong to the selected domain.
- The reviewed judgments have a `domain_id` and an `observations` list. Each observation has a `subject_id`, `surface`, `source_id`, `sha256`, `locator`, exact `quote`, `axis_id` and `value_id`. Scope can identify a deployment or operation where a user interface is irrelevant. One passage can describe more than one scope.
- The question suite has a `domain_id`, `axis_subtype`, `value_subtype` and a list of `cases`. Each case has a unique `id`, the scope and source coordinates, and an `axes` object mapping axis IDs to expected lists of value IDs. An empty list is an explicitly tested unknown. The optional `glossary` object maps reader-facing terms to expected glossary IDs.

### Claims based on individual table rows

Some crawlers save a row label and its description as separate passages. To require proof that the label belongs to the cited description, put a `table_row` reference in both the judgment and its independently authored case:

```json
{
  "structure_url": "https://example.org/archive/27/tariffs.md",
  "structure_sha256": "<digest of original Markdown bytes>",
  "key": {"column": "Service", "locator": "p2", "text": "Retail"},
  "value_column": "Transport"
}
```

The finding's existing `locator` and `quote` identify the value cell. Attach a `table_source` to the matching document for offline verification. Supply `domain_id`, `source_id`, `document_sha256` (the flattened passage digest), `source_url` (the document's `url`), `retrieved_from` (the versioned original's URL), `format: "markdown"`, `text` and `sha256` (the SHA-256 of the exact UTF-8 structural text, including line endings). Retrieve the original from its publisher and record its version. The checker operates on the supplied bytes.

The checker locates unique column names and a unique row key in the original table, verifies the cited cell, and aligns the captured column headings and preceding rows to their original order. It reports `verified`, `rejected`, or `unknown` under `table_row_checks`. A genuine quotation attached to a neighboring option fails. Missing structure, ambiguous labels, an unsupported representation, or an unavailable parser leaves the classification unknown. A case that requires structural proof accepts only judgments verified against its specified row. When the structure is unavailable, review the original before assigning a classification.

Use `basis: documented_option` when a configuration guide describes something a client can select. Use `basis: observed_configuration` to ask whether a specific installation actually used it. A positive observation of that type carries an `instance_id` which must appear in its exact quotation. For example, a dated receipt identifying shipment `TX-43` can establish its recorded route. An observed-configuration question may omit an instance and expect an empty result when the guide records none. A reviewer verifies that the record describes what actually happened to that instance. Legacy rows default to `documented_behavior`.

For a facet whose siblings are mutually exclusive on one operation, declare `one_value_per_operation` in the reviewed judgments. Map each eligible axis ID to a sentence identifying the unit. For example, `{"transport": "One movement of a shipment on one leg."}` describes one mode for a movement. Give the case and its judgments the same `operation_id`. Reuse that ID across passages describing the same operation for the selected subject, surface, basis and instance. The runner reports a conflict with both citations when the valid evidence assigns incompatible values. Separate legs may use different modes. Multi-valued facets and records without a named operation retain their full set of supported values. An empty expected list represents an unknown.

Classify the operator of inference using evidence of who administers the selected model-serving process. A server reachable on the customer’s network establishes network placement. Explicit instructions for the customer to start a server and load the model can support a customer-operated option. Cloud compute used for tool execution, a provider choice or use of customer credentials each answer different questions.

The tool verifies the evidence versions, scope, glossary lookups and classification relationships. A passing suite establishes that those reviewed examples can be represented and retrieved. A reviewer still evaluates whether the cited prose justifies each interpretation and whether other important cases are missing. A case suite with no questions is rejected. Exit status 0 indicates success, 1 indicates failed checks and 2 indicates invalid input. The neighboring test module includes a runnable shipment example with two independent axes.

### Verify one applied topic

Place the same `topic_id` in the cases and judgments. Include `ontology_models` in the revision-pinned snapshot. The runner picks up the bound topic automatically. Pass `--topic` to require the intended ID explicitly, for example in CI.

```console
python scripts/check_vocabulary_cases.py --topic harness-architecture --snapshot domain.json --documents captures.json --judgments harnesses-passage-judgments.json --cases harnesses-vocabulary-cases.json
```

Each scenario and judgment must identify a registered subject and an analyzed source whose digest matches that topic. Their passage coordinates still resolve against the captured text. If an input specifies `analysis_revision`, the applied analysis must match. The domain revision may be newer than the analysis revision. The classification axes, glossary labels and their definitions remain domain editorial records.

Topic registration confirms that a specimen exists. To assign it to a passage, the runner accepts a source with observations for that specimen alone, or a matching observation at the cited locator in a multi-specimen source. A new attribution can precede a topic observation. Record it in the judgments' `subject_attributions` list with the case's specimen, surface and source coordinates, the `anchor_locator`, an exact `quote` containing the registered specimen label, and a `rationale` explaining its role. The anchor can be the same passage or its immediate neighbor within the same captured section. For a passage with explicit attributions, list every reviewed specimen and surface used there. A product mentioned elsewhere in a guide needs its own contextual evidence. The editor decides whether a named product is the client, the backend, or simply an example.

Read `scope` along with `passed`. It reports topic and domain revisions, subject coverage, source counts, and new attributions that precede an extracted observation. The per-subject counts describe expectations. The question results show which ones are supported, including the basis for each classification.

Legacy inventories can omit the topic selection and both topic bindings. Their result reports `scope.mode = domain_only`. It verifies the supplied domain, documents and records. Specimen registration and source membership in an applied topic remain unverified in that mode. A topic-bound input always requires a matching topic snapshot.

### Keep the bundled schema review aligned

When a plugin ships a worked schema-review example, use the archive produced by its reviewed topic. Run `scripts/check_schema_example.py TOPIC.zip EXAMPLE.json --domain DOMAIN --topic TOPIC --revision N --archive-sha256 HASH`. The read-only comparison checks the three archived copies, the review statuses, the expected identity, and every classification decision. It reports changed roles, reasons and edge directions. Exit codes 0, 1 and 2 indicate an exact match, a stale example and invalid input respectively. To update the example, rerun with `--replace-if-sha256 ORIGINAL_EXAMPLE_HASH` after reviewing the differences. Replay the separate RDF competency suite against that same ZIP and its source captures.

### Reader vocabulary and homonyms

Index registered terms within one domain. When a preferred label explicitly has the form `Rail freight (RF)` and the letters agree with the initials, readers can use the full label, the expansion or the initialism. This evidence comes from the catalogued label. To claim that a source uses both forms, identify the exact passage containing them. A regional qualifier such as `Plant inspection (US)` stays attached to its label. Abbreviations absent from the label and general synonyms need separate editorial review.

A glossary question can expect a single term ID, a list of IDs for an ambiguous label, or an empty list for an unmatched label. A reader who asks for `RF` can get both rail freight and rail fare when both terms explicitly register those initials. Display their definitions or ask which sense the reader intends. The stable identity includes the domain, kind and record ID. Identical IDs or labels in another domain cannot provide an answer or verify a quotation.
### Test whether a definition applies across specimens

Split a definition into its identifying property and its optional behaviors.
For each clause, mark what the source actually says about the whole class and what it describes about one implementation. Challenge a universal claim with a contrasting source from the same domain. In Harnesses, the system around a model coordinates work across steps. One guide describes its own sandbox and approvals. Another shows a configuration that allows one tool and denies another. The latter examples support optional policy behavior. Retain their distinct questions, subjects and cited passages.

When a definition changes, renew the reviewed support against the new definition digest. Reopen each quotation by domain, source, digest and passage. Test that the previous wording and a witness from the wrong capture both fail review.
