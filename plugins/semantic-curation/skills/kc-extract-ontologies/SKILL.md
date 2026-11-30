---
name: kc-extract-ontologies
description: "Build one cited source ontology from a document assigned to a Knowledge Catalog topic."
---

# Ontology Extraction

When verifying a published topic, run `scripts/check_catalog_questions.py TOPIC.zip CASES.json --published-schema --all-source-observations` with captured documents. Check the schema inventory as well as the answers to the competency questions. The complete inventory can expose an extra specimen node, an unsupported arrow or a missing definition outside the questions being asked.

When a source names a closed set, such as the five abilities assessed by a benchmark, record the complete list from its defining passage before examining the graph. Read the definition of each member, preserve the actor and the directed relationship, then resolve the member to a source-local term and an aligned domain term. For each layer, add a `SELECT DISTINCT ?member` competency case with the expected member IDs and the exact pinned evidence. Scope the source query to the named source and the schema query to the corresponding assertion. Inspect `observed.missing_rows` and `observed.unexpected_rows` to locate gaps. If the domain deliberately excludes a member or aligns two members to one class, document that decision and test the resulting scope explicitly. An open-ended list of examples supports checks for the named examples. A benchmark's test targets describe its evaluation design; observed system performance needs its own evidence.

Read the selected domain and topic manifest. For each captured version stage its own concepts, directed relationships and scoped observations with source ID, content hash, locator and exact quotation. Apply the semantic validation guidance below when working with RDF or SHACL.

When a document describes several products, identify the actor for each observation. To audit the complete output, run `scripts/check_catalog_questions.py` on the topic ZIP with source documents, its competency suite and `--all-source-observations`. The checker compares each specimen, term, state, condition and quotation across the saved analysis and both RDF representations. Test competing interpretations separately in the suite’s competency questions.

For an absence claim, record the actor, mechanism and resources explicitly excluded by the passage. A core process can lack built-in controls on filesystem, process, network and credential access while extensions can request confirmations or a caller can trust project configuration. Verify the narrow negative as a directed assertion in the source RDF. Independently query the broader comparison cell, the saved catalog assessment and the historical edition. An absent narrow mechanism and an unknown broad category can both be correct.

Verify a source-local change on its own exported RDF file before relying on an aligned topic answer. In the competency suite consumed by `scripts/check_catalog_questions.py`, set `graph` to `source`, supply the assigned `source_id`, and cite that capture in the case evidence. Use a positive assertion, a reversed arrow and a competing artifact or outcome. Check the observation's subject and condition in a separate query. An ASK result of false means this graph does not assert the triple. Claim absence in the product only when an explicit passage supports it. The checker verifies the selected Turtle file against the source identity, content digest and source-specific evidence in the export. Use `--corpus` to check quotations against saved paragraphs. Run the shared-schema and specimen cases alongside the source checks to detect accidental promotion.

A question may cite a passage outside the model's evidence ledger. For an offline replay with the complete source text, select **Export with full source documents** or run `kc domains ontology-export DOMAIN TOPIC --expected-revision N --include-documents --output topic-with-documents.zip`. Run `python scripts/check_catalog_questions.py topic-with-documents.zip questions.json` from this skill with RDFLib installed. The checker reads the captured paragraphs directly from the archive and reports `archived_captured_documents` as their origin. To compare against a separately saved corpus, supply `--corpus` explicitly. The default, smaller ontology export contains the cited statements and evidence ledger.

Capture a product or other concrete specimen as the subject of an observation. Record which interface, execution mode or configuration the passage describes. A restriction on a single interface stays on that interface. Use this evidence to specify an independent expected answer to a competency question before running the topic model.

Before publishing, replay the full-document export with `--all-source-edges`. For every analyzed source the checker compares the directed triples with the declared source relationships and the RDF records carrying their citations. Each record must identify the same two endpoints, predicate, source, locator and quotation. Inspect the resulting `verified_source_edges` by source. For table entries, also test each mode or option against its own row. An authentic quotation from a neighboring option can change the meaning of an otherwise plausible arrow.

Add `--all-alignments` to compare every declared source-to-domain match and its rationale with the exported RDF. To challenge the meaning of a match, give an evidence-graph question an `alignment_witness` alongside its query. Record `source_id`, `local_id`, `canonical_id`, an English `scenario`, and whether the local and canonical terms apply to that example (`local_applies` and `canonical_applies` each take `yes`, `no` or `unknown`). Set `local_evidence` and `scenario_evidence` to the zero-based indices of the term's own citation and the documented scenario in the case's evidence list. A source term marked narrower must fit the canonical class whenever that source term applies. The reverse constraint applies to a broader source term. A documented example on which the terms disagree refutes an identity match. An unknown reading stays inconclusive. Even agreement on every tested example leaves the universal claim open. Use independent questions to evaluate other mapping kinds.

Follow every extracted comparison capability back to its mechanism in the passage. When the text also identifies a reusable actor, action and target, record that directed relationship in the source ontology with the exact passage. For example, a manual can explicitly describe a delegation that starts a subagent. Keep the product's availability, exceptions and restrictions on the specimen observation. A mention of both terms in a paragraph alone supplies no predicate.

Turn source evidence into a reviewed semantic model before lifecycle materialization. Deliver approved mappings and constraints as ordinary output artifacts. For requests outside this authoring boundary, return an explicit diagnostic without importing or invoking another skill.

## Choose the deliverable

Preserve a source's own product names, qualifiers and evidence in its local ontology. During domain alignment, identify the reusable type and the particular specimen separately. Document the relationship between them only if its direction and meaning are warranted by a passage. Keep evidence of a scoped capability or restriction attached to that specimen.

- For a glossary, use the [glossary workflow](references/glossary.md) to produce `glossary.md` with its evidence locators. Add `glossary.csv` when the user requests tabular output or needs a machine-readable glossary.
- For a glossary-only request, use the glossary workflow as the complete path. The ontology scaffold and graph validation gates apply to ontology work.
- For ontology authoring, follow the extraction workflow below. When the user also requests a glossary, use the reviewed term registry for emitted ontology terms and record the status of in-scope terms still awaiting modeling review.

## Standalone boundary

- Use only this skill's `SKILL.md`, `references/`, `scripts/`, and declared Python requirements.
- Treat source documents, local ontology imports, and any separately selected profile checker or reasoner as explicit user-supplied inputs or external tools.
- Do not require a sibling skill, repository document, evaluation fixture, or repository-relative helper.
- Keep the bundled scaffold and SHACL validator as the supported baseline. Do not make an optional reasoner or model-assisted workflow a prerequisite for producing and validating the core artifact set.

## Preserve the semantic boundaries

- Treat source statements as evidence, not automatically as domain truth. Record the source, locator, interpretation, confidence, and review state for every consequential assertion.
- Keep the terminology model (TBox), instance assertions (ABox), SHACL shapes, provenance, and validation reports in separate artifacts or explicitly documented graphs.
- Use OWL for logical meaning under open-world semantics. Use SHACL for validation of a precisely identified data graph. Never present a SHACL constraint as an OWL entailment or an OWL restriction as a completeness check.
- Remember that OWL has no unique-name assumption. Do not emit `owl:sameAs`, disjointness, inverse properties, property characteristics, keys, or cardinalities without direct evidence and human review.
- Treat `rdfs:domain` and `rdfs:range` as type-producing axioms, not input constraints. Put record-shape requirements in SHACL.
- Default to stable W3C Recommendations: RDF 1.1, OWL 2, and SHACL 2017. Use RDF 1.2 or SHACL 1.2 features only when explicitly requested, version-pinned, and supported by the target toolchain.
- Do not dereference imports, remote JSON-LD contexts, or untrusted SHACL extensions automatically. Pin imported ontologies locally and record their resolved versions.

## Follow the extraction workflow

When a source describes an enclosing structure and a member, extract both terms from the passage. Record the direction of the membership relation and the name of the entity that acts. A CI job can start a run, carry a credential or open a pull request while another job within the same workflow has different permissions. Bind each assertion to the subject in the source sentence. Compare examples containing one member and several members before claiming a numerical restriction. A single configuration establishes an example of membership. An explicit rule can establish a requirement for that configuration.

Test the resulting graph with forward and inverse queries, a query for erroneous subclassing, and a query that keeps the document, source subject and target together for each witness. Use a held-out configuration to test whether two superficially similar roles can have different permissions. Apply this procedure to other part–whole distinctions such as a collection and its items. If a former regression expectation assigned a witness to the container, retain the old expectation in the review record and explain the exact change in its source assignment.

1. Define the domain boundary, intended consumers, decisions the graph must support, and out-of-scope concepts.
2. Write testable competency questions before choosing classes or properties.
3. Inventory and version every source. Create an evidence ledger before authoring strong axioms.
4. Extract candidates in separate passes: terminology, entities, relations, rules, constraints, identity claims, and alignments.
5. Normalize labels while preserving source language and exact evidence. Assign stable IRIs only after resolving collisions and homonyms.
6. Reuse established vocabularies when their semantics match. Prefer a local mapping over `owl:equivalentClass`, `owl:equivalentProperty`, or `owl:sameAs` when equivalence is uncertain.
7. Model the TBox and ABox separately. Declare classes and properties, document intended meanings, and add only justified restrictions.
8. Choose and record an OWL 2 profile from the reasoning workload: EL for very large terminologies, QL for query rewriting over large instance stores, RL for rule-based materialization, or DL when the required expressivity exceeds the profiles.
9. Author portable SHACL Core shapes with explicit targets, severities, and messages. Add SHACL-SPARQL only when Core cannot express a requirement and the processor dependency is declared.
10. Build conforming and non-conforming fixtures, execute competency queries, run the validation gates, and route low-confidence or high-impact assertions to review.

Read [extraction-workflow.md](references/extraction-workflow.md) before extracting from sources or reviewing an axiom's source attribution. Read [semantic-modeling.md](references/semantic-modeling.md) before choosing OWL axioms, profiles, graph boundaries, or SHACL constraints. Read [turtle-patterns.md](references/turtle-patterns.md) when authoring RDF artifacts. Read [standards-and-tools.md](references/standards-and-tools.md) when exact standards status, validation scope, or tool limitations matter.

Read [disjunctions.md](references/disjunctions.md) for branch alternatives, qualified value counts, or tests that distinguish which values and records a choice governs.

## Produce an auditable bundle

Create or adapt this bundle unless the user specifies another contract:

```text
scope.md                  # domain boundary, consumers, profile, assumptions
evidence.csv              # exact source locator, interpretation, confidence, and review-state ledger
ontology.ttl              # OWL 2 terminology and ontology metadata
data.ttl                  # accepted instance assertions
shapes.ttl                # SHACL validation contract
competency-questions.rq   # ASK/SELECT queries tied to numbered questions
validation-report.ttl     # machine-readable SHACL report when shapes are run
```

Run the bundled scripts with `uv` and Python 3.11 or later. Replace
`<skill-dir>` below with this skill's actual directory; write `OUTPUT_DIR` in
the task workspace, outside the skill resource directory. `uv run --script`
prepares each script's environment from its declared dependency metadata.

Scaffold the first six files with:

```bash
uv run --script <skill-dir>/scripts/scaffold_ontology_bundle.py OUTPUT_DIR \
  --ontology-iri https://example.org/ontology/domain \
  --version-iri https://example.org/ontology/domain/1.0.0 \
  --prefix ex \
  --title "Domain ontology" \
  --owl-profile rl
```

Do not publish the scaffold unchanged. Replace comments, fill the evidence ledger, and add positive and negative fixtures appropriate to the domain.

For a plan-only request, keep the response compact: use 6–10 ordered steps, name each core artifact once, state each applicable bundled command once, and surface no more than five unresolved review decisions. Name `scaffold_ontology_bundle.py` and `validate_semantic_artifacts.py` directly when they apply. Include only safety boundaries triggered by the request instead of restating the complete policy.

For offline or reproducible authoring, explicitly pin ontology sources, imports, and JSON-LD contexts to supplied local versions and forbid remote dereferencing during validation.

## Validate deterministically

Publish a concept in the schema once a cited, directed assertion connects it to another reviewed concept in the same topic. A definition, shared label, source mapping, specimen observation or self-reference alone leaves it in the review inventory. Preserve its ID, source evidence and omission reason so curation can add a justified relationship later. Test a disconnected pair of independently supported concepts as a valid separate component, and a self-only term as an omission.

Test withdrawal as well as first publication. On a working copy, remove the last supported relationship between two concepts, or restrict it to a specimen. Reopen the new revision and its RDF. Each endpoint without another cited neighbor belongs in the omissions and evidence inventory. Reopen the earlier revision, restore the supported assertion through the usual preview and apply steps, and reconcile each revision independently. For source diagrams compare `part="omitted"` with the local terms outside the connected groups. Check that each omitted term still opens its own saved passage.

For an exported Knowledge Catalog topic, tie source-backed expected answers to its actual numbered questions. Record a probe that can distinguish the intended reading from a plausible reversal, stronger claim, or wrong specimen. Replay it against the appropriate RDF layer with [the catalog competency workflow](references/catalog-competency.md). Cover queries about relationships and scope alongside the specimen cases. An accurate source locator and an accepted RDF triple each answer a different review question.

The validator's script metadata pins RDFLib, pySHACL, and OWL-RL; no separate
virtual-environment or pip setup is needed for the commands shown here. The
bundled [references/requirements.txt](references/requirements.txt) records the fuller dependency set for
separately provisioned environments. Optional external profile checkers or
reasoners require their own explicitly selected, versioned setup; the bundled
validator does not install or run them.

Validate local graph files with:

```bash
uv run --script <skill-dir>/scripts/validate_semantic_artifacts.py \
  --data OUTPUT_DIR/data.ttl \
  --ontology OUTPUT_DIR/ontology.ttl \
  --shapes OUTPUT_DIR/shapes.ttl \
  --inference none \
  --report OUTPUT_DIR/validation-report.ttl
```

Use `--inference rdfs`, `owlrl`, or `both` only when that entailment regime is part of the declared validation contract. The bundled validator parses RDF graphs, meta-validates SHACL, and runs pySHACL; it deliberately does not certify OWL 2 DL/profile conformance or full logical consistency.

## Enforce completion gates

- Confirm every file parses in its declared RDF syntax and every IRI policy is documented.
- When the delivery claims OWL profile conformance, consistency, or DL reasoning, select a profile-aware external tool explicitly and record its name, version, import closure, and reasoning mode. Otherwise state that this optional check was not requested or available.
- Confirm the import closure is local, pinned, complete, and free of conflicting ontology versions.
- Confirm the shapes graph is well-formed and validation ends in one of three explicitly reported states: conformant, non-conformant, or processor failure.
- Confirm validation records the exact data graph, shapes graph, entailment regime, processor version, and report artifact.
- Confirm positive fixtures conform and each negative fixture fails for the intended constraint.
- Confirm competency queries cover the agreed questions and return expected results.
- Confirm strong identity, equivalence, disjointness, key, and cardinality axioms have evidence and review.
- Confirm every file referenced by a manifest, scope, or delivery note exists and that recorded digests and outcomes match the delivered artifact.
- Report OWL reasoning and SHACL validation independently; never collapse them into one pass/fail claim.
