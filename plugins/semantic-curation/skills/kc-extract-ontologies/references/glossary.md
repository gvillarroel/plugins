# Author a source-backed glossary

Use a glossary to explain the terminology in scope. Record the source
versions and the vocabulary or language coverage at the top of
`glossary.md`. Start with the user's term list when supplied. For
discovery, choose terms supported by the material in scope. For each
term, include the preferred term, stable IRI or
scoped identifier, kind, language, definition and its status, supported
aliases, and source locators. Use the authored ontology's IRI for an
emitted term. A stable local glossary identifier can anchor a term that
has no IRI yet.

## Test a catalog definition against its primary citation

An exact quotation can answer a different question from the definition. For each
assertion, record a question and independently identify the minimum words that
answer it, including necessary conditions. Keep separate questions for a term's
meaning, the spelling of an abbreviation, and properties of one example. In the
catalog glossary, a term currently carries one primary definition citation.
If that citation supports only part of a definition, narrow the definition or
record the additional claim with its own source in the working material.

Run `scripts/check_glossary_evidence.py SNAPSHOT.json DOCUMENTS.json REVIEW.json`
to test reviewed assertions. Use a domain report snapshot containing the
registered glossary and source items. Provide captured documents with
`domain_id`, `source_id`, `sha256` and ordered `passages`, each containing
`locator` and `text`. The script verifies the SHA-256 of the passage texts
joined with two newline characters. The review names the expected current
domain and revision and binds the assertions to the exact definition text.

For a domain-wide review, pass `--require-all-terms`. The result identifies every
unreviewed term in the selected domain. The default evidence basis checks whether
the primary quotation shown to a reader contains the accepted answer for every
claim. Use `--basis corpus` to include additional passages the reviewer has judged
to support each claim. Inspect `supporting_passages` and
`all_claims_in_primary_citation` to locate definitions that require a second
passage. Both modes verify the displayed quotation and its document digest.
When the catalog snapshot pins a source hash, only that capture can supply
evidence. The runtime example `examples/harnesses-glossary-claims.json` contains
English review questions, exact answer spans and passage coordinates for a
specific Harnesses revision. To review a newer revision, first compare its
definitions and source captures, then record the review against that revision.

Match the strength of the question to the exact wording of the definition.
If a definition makes a condition necessary, ask what requires it in the
stated scope. An example of an available configuration answers a different
question. In a modal review, use `"modality": "possible"` or
`"modality": "required"` on the claim and on each accepted witness.
Review the passage independently before assigning its label. A conflict
is reported even if the quotation is verbatim. The checker compares these
human judgments; it does not infer them from wording.

Try a documented example whose mechanism is identifiable but whose caller
is unspecified. Ask whether the definition can classify the mechanism
without supplying an actor. Keep that unknown caller separate from a
configuration that explicitly names one and from a record of an actual run.

With `--emit-support-proposal`, the same command verifies the reviewed corpus
and emits arguments for `preview_glossary_support`. Each upsert contains the
complete reviewed witness list for one term and claim. Compare that list
with existing registrations before applying a replacement. An empty change
list means the reviewed claims need no additional citation. When a change
is requested, use `apply_glossary_support` with the returned proposal ID
and the same revision. Reopen the definition, follow each returned
`read_domain_document` request and compare its exact text with the witness.

```json
{
  "domain_id": "tides", "domain_revision": 4,
  "terms": [{
    "term_id": "float", "definition": "A device for measuring water height.",
    "claims": [{
      "id": "measurement", "question": "What does the device measure?",
      "accepted_witnesses": [{
        "source_id": "manual", "sha256": "<captured document SHA-256>",
        "locator": "p1", "quote": "The float measures the height of the water."
      }]
    }]
  }]
}
```

Each claim can have several acceptable witnesses. An empty witness list
records a claim still needing evidence. Check the reported literal quotation
and the status of each claim. A successful result means the selected
citation contains an independently reviewed witness for every declared
claim in the selected definitions. A changed definition needs fresh review.
The counts show how much of the glossary this set of judgments covers.

- Use `source-backed` for a definition stated by the source or faithfully
  paraphrased from it. Preserve qualifiers, exceptions, and the applicable
  version. Cite the operative source and any evidence that establishes
  its scope. Mark direct quotations as quotations.
- Use `working` when the user asks for proposed definitions and the
  available evidence supports a provisional interpretation. Keep the
  evidence and the open question visible.
- Use `missing` with an empty definition when a usable definition is
  unavailable. Cite a term occurrence as evidence of its use and mark
  the locator as an attestation. If a requested term has no occurrence,
  record that gap in Markdown and leave the source locator empty.
- Record aliases only when the evidence supports their use for that
  same term. Preserve alias language and cite the evidence in the
  entry. Keep homonyms and narrower or broader concepts separate.
  Flag conflicting definitions with their distinct source scopes and
  locators in Markdown. Apply a precedence rule only when the source or
  user establishes it. If the conflict leaves the requested scope
  without a usable definition, keep the primary definition empty and
  record the conflict alongside its `missing` status.
- Keep classes, object properties, data properties, individuals, and
  other concepts distinct. Put the declared semantic kind alone in the
  kind field. Put catalog labels such as “index entry” in the evidence
  note or source locator. Use separate rows for language variants where
  needed and identify translations explicitly.

When emitting `glossary.csv`, derive it from the same entries. Use one
row per identifier, kind, and language, sorted by those fields. Use
the following header.

```csv
id,term,kind,language,definition,definition_status,aliases,source_locator
```

Write aliases in the row's language as a JSON array of strings inside
the CSV cell and use an empty array when there are none. Use standard
CSV quoting and UTF-8.
Make the source locator point to an exact versioned passage or to a
resolvable evidence ledger record. In Markdown, retain scope notes and
other review details alongside the same core fields. Glossary wording
is documentation. Use the ontology authoring workflow to review any
corresponding formal axiom.
