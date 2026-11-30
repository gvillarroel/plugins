# Artifacts and mechanical checks

Keep a separate instance graph, evidence ledger, and review queue.
Keep the original ontology available by version and digest. Record
the effective local import closure and the ontology format used.

## RDF and evidence

The bundled helper accepts local Turtle (`.ttl`) and N-Triples (`.nt`).
It recognizes explicitly declared named OWL or RDFS classes, OWL object,
datatype and annotation properties, and generic RDF properties. The
inventory also includes explicitly declared OWL named individuals and
SKOS concepts. The helper lists unresolved import IRIs and reads only
the file you pass. For other
formats or vocabularies, use a suitable local processor or check the
mapping against the supplied schema directly. Identify which checks ran.

```text
uv run --script SKILL/scripts/check_extraction.py inventory --ontology schema.ttl --output vocabulary.json
uv run --script SKILL/scripts/check_extraction.py check --ontology schema.ttl --data data.ttl --evidence evidence.json --source-root . --output checks.json
```

Replace `SKILL` with this skill's directory. The `check` command uses
the selected effective ontology file, named RDF subjects and objects,
and UTF-8 text source snapshots. Use the original text or CSV when
available. For PDFs, DOCX or spreadsheets, keep a versioned text
snapshot with its original page, section, row, or cell locators.
Keep original-file and snapshot provenance together. The helper
checks the cited snapshot. Review the snapshot against the original
when OCR, rendering or normalization affects evidence.

Use this evidence JSON structure with the SHA-256 values of the exact
ontology and source snapshot bytes. Use workspace-relative source
paths and absolute IRIs or an explicit absolute RDF base. A relative
IRI with an implicit file base can change meaning if the file moves.

```json
{
  "ontology_sha256": "<ontology SHA-256>",
  "sources": [
    {"id": "register", "path": "sources/register.txt", "sha256": "<source SHA-256>"}
  ],
  "assertions": [
    {
      "subject": "urn:records:permit-17",
      "predicate": "urn:example:issuedBy",
      "object": {"iri": "urn:records:office-5"},
      "source_id": "register",
      "locator": "row 12",
      "quote": "Office 5 issued permit 17."
    }
  ]
}
```

For a literal, use `{"value":"012","datatype":"http://www.w3.org/2001/XMLSchema#string"}`,
`{"value":"solicitud","language":"es"}`, or `{"value":"text"}`.
Use the exact lexical value and the same datatype or language as the
asserted RDF term. For matching and fingerprinting, the checker treats
bare strings as equivalent to explicit `xsd:string` and lowercases
language tags. It preserves the lexical form of the literal. Repeat an
assertion row for each independent source fragment. The helper checks
a free-form locator for presence. Supply
optional `start` and `end` to bind the quote to a specific occurrence.
These are zero-based Unicode character offsets into the decoded snapshot
with an exclusive end.

The check binds evidence to actual asserted triples, detects missing
or extra evidence rows, and checks literal quotes against pinned source
bytes. It checks the local declared vocabulary and basic object versus
literal kind. It emits an order-independent asserted-graph fingerprint
for named-node data. Exit 0 means these mechanical checks passed. Exit 1
means the report contains violations. Exit 2 means an input or I/O error
prevented checking. Inspect the JSON status and findings.

Review whether each quote and its surrounding context actually warrant
the assertion. Check identity, ontology meaning, completeness, and
SHACL or OWL reasoning separately. A literal quote, declared predicate,
or matching fingerprint establishes only the corresponding mechanical
property.

## Inspect numbered source lines

Use the numbered view when choosing citation line ranges from a pinned
UTF-8 snapshot. Supply the source path relative to the root and the
SHA-256 from its source pin.

```text
uv run --script SKILL/scripts/check_extraction.py lines --source-root . --source sources/register.txt --sha256 SOURCE_SHA256 --start-line 10 --end-line 16
```

For a saved manifest with a `sources` array of `path` and
`sha256` entries, you can pass `--manifest manifest.json`
in place of `--sha256 SOURCE_SHA256`. Use the exact path
recorded in the manifest. Both options check the local file
against the supplied pin.

The JSON contains the original line count and numbered text. Omit the
range for a short source. Numbering starts at one and counts blank lines.
LF and CRLF both delimit lines, and the view keeps the same numbers as
`bind` and `materialize`. Use the selected numbers in the plan. The
binder reconstructs the exact quote from the original snapshot.

## Bind exact text from selected lines

For UTF-8 source files with line locators, draft the asserted graph and
a selection JSON file. The selection has exactly two top-level keys,
`sources` and `assertions`. The command computes the ontology digest
from the supplied ontology file. The following selection cites line
12 for an `issuedBy` assertion.

```json
{
  "sources": [
    {"id": "register", "path": "sources/register.txt", "sha256": "<source SHA-256>"}
  ],
  "assertions": [
    {
      "subject": "urn:records:permit-17",
      "predicate": "urn:example:issuedBy",
      "object": {"iri": "urn:records:office-5"},
      "source_id": "register",
      "start_line": 12,
      "end_line": 12
    }
  ]
}
```

Use inclusive one-based LF line numbers and the smallest passage that
supports the assertion. Cite multiple passages separately when needed.

```text
uv run --script SKILL/scripts/check_extraction.py bind --ontology schema.ttl --data data.ttl --selection selections.json --source-root . --output evidence.json
```

Use `python3 SKILL/scripts/check_extraction.py bind` with the same
arguments when the declared RDFLib dependency is already installed.

The binder checks the pinned sources and builds exact quotes, offsets
and locators from the selected lines. It writes the evidence ledger
after checking the asserted graph and every citation. Preserve the
selection file with the review when reproducing the extraction.

Both `bind` and `materialize` accept `--manifest manifest.json`
when the source roster already exists. In this mode, the selection
contains only the `assertions` array. For each assertion, use the
manifest row's `source_id` or `id` as the `source_id` value. When
the manifest row has neither field, use its exact `path`. Every
source in the manifest is checked and recorded in the evidence ledger.
Use a manifest that corresponds to the intended source scope.

## Materialize a graph and evidence from one plan

When starting with pinned UTF-8 sources and an ontology, draft the
same selection JSON and list each asserted fact there. Include
supported types and ownership links explicitly. Use separate rows
for independent evidence fragments that support the same fact.

```text
uv run --script SKILL/scripts/check_extraction.py materialize --ontology schema.ttl --selection selections.json --source-root . --output-dir result
```

To reuse the source roster and pins directly, pass the saved manifest
with an assertions-only selection.

```text
uv run --script SKILL/scripts/check_extraction.py materialize --ontology schema.ttl --selection selections.json --source-root . --manifest manifest.json --output-dir result
```

Use a new output directory under an existing parent. The command
validates the claims and writes `data.ttl` and `evidence.json`.
The graph uses sorted N-Triples syntax, which is a subset of Turtle.
Several evidence rows can refer to one asserted triple. Use the
existing `bind` command when you already have an asserted graph.

Review class assignments, missing facts, and whether each passage
supports the assertion. Run supplied SHACL shapes separately.

## Review output

In `review.md`, include the source roster and scope, counts of accepted
and held assertions, unmapped terms or relationships, identity
ambiguities, conflicting claims, and missing or unreadable evidence.
Include source locators and enough surrounding context for a reviewer to
decide each item. Report both the checks performed and their scope.
For an unresolved alternative, group its candidate assertions under a
shared source locator and record whether the choice rule is known.
For a validation finding, report the targeted record, shape and constraint
component, affected path or value when present, and expected versus
observed condition. A source can establish a fact that violates a shape.
Keep the cited fact and the validation result in their respective layers.
