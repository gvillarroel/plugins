---
name: kc-pdf
description: "Generate and visually verify a Knowledge Catalog domain report, its diagrams, source citations and PDF navigation."
---

# PDF Skill

### Reader edition

Use `approval_filter="all"` for the full current draft. It includes unchanged approved entries
and the current wording of pending entries. A proposed deletion disappears from this draft and
remains visible in the changes-only edition. In every full edition, including the specimen review,
verify that the first bookmark opens the domain context before the ontology schema.

In a changes-only edition, follow the ontology atlas with a taxonomy hierarchy when a recorded
`broader` link changes. Read each side from its own editorial version. Verify the exact source,
document hash, locator and quotation. Show additions with a solid burgundy branch and a plus sign.
Show removals with a dashed gray branch and a minus sign. For a move, use the same linked change
ID under its previous and proposed parent. Keep specimens and comparison records in the details.
An edit to a description or quotation alone leaves the hierarchy unchanged.

Pin the domain revision for the entire export. Use `approval_filter="approved"` for the general report and `approval_filter="pending_changes"` for a review of proposed changes. Compare each pending item with its last approved version in this domain. Show its location and what accepting it would do. Mark added and removed text with different colors and explicit text or typographic cues. For edits, show enough surrounding wording to read the result. Use the recorded source version and locator. Identify an unavailable historical value explicitly. Check additions, edits, deletions, reapproval and an empty queue. Ensure the review PDF contains only affected items and their supporting context. In the approved report, check that a proposed edit or removal preserves the last available approved wording. Compare the pending definition count on every page of both PDFs with `review_domain_content`.

Open a pending ontology review with the selected domain’s context, its approval state and the number of definitions awaiting approval. Use the reviewed topic’s first applicable map focus for the opening graph. Trace each displayed subject, predicate and object to both an affected ledger entry and its pinned source passage. Link predicates to the change and its evidence. Partition large graphs at shared concepts, with labeled arrows and links to adjoining sheets. Draw a deletion from the archived approved schema when its recorded triple and source passage can be verified. Keep named validation specimens in the supporting details. For a fully pending domain, compare the union of the diagrammed triples with the evidenced, connected schema, then check that each panel fits the page.

Use a compact approval table at the start of the general report. Give each orphan concept its own linked name and definition. Use the validation questions to identify missing context. For a resolved question, link the answer to the passages that make it possible to answer. For an unresolved one, name the evidence still needed. A new pending source outside the approved study leaves verified answers for that study available. Recheck each answer against its original scope, document version and quoted passage.

Export one selected domain and revision with `export_domain_report`. Inspect comments in the annotated PDF itself. Render the pages with annotations visible. Handwriting can be stored as stamps with no extractable comment text. Compare the revised page, its links and its context with each marked original page.

Open with a short account of what the domain covers, who uses it and where the system operates. Use the domain's own saved context and scope. Follow it with the domain map, classification hierarchy and directed ontology atlas. On each atlas sheet, check the labels, arrow direction, branch links and return path. Each visible node must have a cited relationship to another node on that sheet. List each orphan outside the reader graph, give its definition beside its name and link the glossary entry. Retain the omission reasons in the technical edition. Where a topic spans several perspectives, label the diagrams with the question or perspective they actually represent. Verify the atlas covers the supported relationships.

Read a category and a concept definition at print size. The text should explain what the term designates, how it connects to a neighboring concept and what a real example illustrates. Check the passage and preserve its limits. Label a constructed example explicitly. Use names of products in scoped examples and citations. Keep abstract class nodes reusable across products.

Start one glossary before the first definition. Nest categories, ontology concepts, taxonomy definitions and catalog terms under that heading; follow the same order of title, definition, connections and cited example whenever the sources support those fields. Group records only when their identity has been reviewed. Keep distinct meanings with the same label distinguishable. Use a short bibliography and an alphabetical schema index for lookup. Finish with the domain’s validation questions. For each, print the question, answer and linked expected sources. Mark an unresolved question when the available evidence cannot answer it. Check the named specimens and their scoped differences in the validation summary. Check context citations, taxonomy links, graph links to definitions, references and index destinations on the final PDF. Exercise a domain without a topic analysis as well as the reviewed domain.

### Specimen review and evidence exports

Use `format="pdf_with_specimens"` for the connected-component directory, source alignments, detailed relationship tables, readings of predicates, source-local vocabulary and specimen results when available. Compare them with the workspace at the same revision. Trace at least one directed relationship with multiple witnesses and check both endpoints, predicate, quoted text, locator and captured document version. Check a concept with multiple taxonomy parents, a source-specific term and an isolated concept.

For multi-source glossary claims, group witnesses by term and claim ID. Check the reader's question once and follow each source to its exact quotation. Verify current and historical captures, and keep review notices visible for mismatches. To reproduce the full evidence use `format="glossary_zip"` and run `python glossary.zip --domain DOMAIN --revision N`.

## When To Use

In a domain report, read a general glossary definition beside its cited implementation example. Check whether words such as *can*, *requires* and *always* match the evidence. When the print edition refers to several requirements, follow each question to its own saved passage. A product example can illustrate the class while leaving other implementations open.

- Read or review PDF content where layout and visuals matter.
- Create PDFs programmatically with reliable formatting.
- Fill and validate interactive PDF forms.
- Validate final rendering before delivery.

## Workflow

1. Prefer visual review: render PDF pages to PNGs and inspect them.
   - Use `pdftoppm` from the bundled runtime or system Poppler when available.
   - If unavailable, install Poppler or ask the user to review the output locally.
2. Use `reportlab` to generate PDFs when creating new documents.
3. Use `pdfplumber` or `pypdf` for text extraction and quick checks; do not rely on text extraction for layout fidelity.
4. After each meaningful update, re-render pages and verify alignment, spacing, and legibility.

### Preserve Chinese, Japanese, and Korean text

For an editable HTML report and its PDF, print the same HTML with its print styles and fonts when browser printing is available. If the fallback draws text with PyMuPDF and embeds a Noto CJK OpenType/CFF face, start from the original face for each weight. When subsetting with FontTools before embedding, retain the glyph IDs. Its default subset renumbers glyphs while the CFF character IDs retain their original values. The PDF can then extract the intended text and paint unrelated glyphs or blank space.

```python
from fontTools import subset

subsetter = subset.Subsetter(options=subset.Options(retain_gids=True))
subsetter.populate(text=all_drawn_text)  # Include headings, labels and page numbers.
subsetter.subset(face)
```

For this PyMuPDF fallback, save and embed the resulting face. Poppler can display the intended text even when other viewers paint the wrong glyphs. Reopen the final PDF in PyMuPDF, render a page containing each font and weight with `page.get_pixmap()`, and read a representative source phrase in the saved images. If any characters differ from the source, regenerate with the original face or an embedded TrueType font covering the text and check the images again.

## Fill And Validate AcroForms

Visual review alone is not a correctness check for a fillable PDF. A page `/Widget` annotation can render a value from its appearance stream while the canonical `/AcroForm/Fields` tree is missing or contains a stale value.

1. Keep the result interactive by default; set `flatten=True` only when the user explicitly requests a completed, static form. Preserve the source PDF, and do not flatten a signed PDF without an explicit workflow decision.
2. Inspect both representations before filling: enumerate fields from `reader.get_fields()` and `/Widget` annotations from every page's `/Annots`, following `/Parent` and `/Kids`. If a widget and a canonical field have the same name but are distinct objects with no `/Parent` relationship, do not call `reattach_fields()` blindly: it can create a second top-level field with the same name. Report the ambiguity or produce a static result.
3. Recover genuinely orphaned widgets, fill all pages, and write the result with `pypdf`:

```python
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject

reader = PdfReader(input_pdf)
writer = PdfWriter()
writer.clone_document_from_reader(reader)

# Restores widgets that are missing from /AcroForm/Fields.
writer.reattach_fields()
fields = writer.get_fields() or {}
missing = set(expected_values) - set(fields)
if missing:
    raise ValueError(f"Form fields not found after repair: {sorted(missing)}")

values_to_write = dict(expected_values)
if flatten:
    # Paint every existing value before removing every widget.
    values_to_write = {
        name: field.get("/V", "/Off" if field.get("/FT") == "/Btn" else "")
        for name, field in fields.items()
    }
    values_to_write.update(expected_values)

writer.update_page_form_field_values(
    None, values_to_write, auto_regenerate=False, flatten=flatten
)

if flatten:
    # pypdf's flatten=True paints appearances but does not remove widgets.
    writer.remove_annotations(subtypes="/Widget")
    writer.root_object.pop(NameObject("/AcroForm"), None)

with open(output_pdf, "wb") as stream:
    writer.write(stream)
```

4. Reopen the written PDF before delivery. For an interactive result, require every expected field to be present in `get_fields()` with the expected `/V`, enumerate page widgets again, and confirm their effective `/V` (the widget value or inherited `/Parent` value) agrees. Confirm each updated widget has a non-empty `/AP` `/N` appearance and render the final pages to catch stale or clipped appearances. Do not rely on `/NeedAppearances` or a successful PNG render as proof that logical field data was updated.
5. For a flattened result, require zero `/Widget` annotations and no remaining `/AcroForm` field tree after reopening, then render the final pages. Keep an editable copy when the user may need to revise the form.

## Temp And Output Conventions

- Use `tmp/pdfs/` for intermediate files; delete them when done.
- Write final artifacts under `output/pdf/` when working in this repo.
- Keep filenames stable and descriptive.

## Dependencies

Prefer the Codex bundled workspace/runtime dependencies when available. The primary runtime is expected to include:

- Python packages: `reportlab`, `pdfplumber`, `pypdf`
- Rendering tools: `pdftoppm` and `pdfinfo` from Poppler

If a dependency is missing, install only what is needed.

Python packages:

```bash
uv pip install reportlab pdfplumber pypdf
```

If `uv` is unavailable:

```bash
python3 -m pip install reportlab pdfplumber pypdf
```

System tools for rendering:

```bash
# macOS (Homebrew)
brew install poppler

# Ubuntu/Debian
sudo apt-get install -y poppler-utils
```

If installation is not possible in this environment, tell the user which dependency is missing and how to install it locally.

## Environment

No required environment variables.

## Rendering Command

```bash
pdftoppm -png "$INPUT_PDF" "$OUTPUT_PREFIX"
```

## Quality Expectations

- Maintain polished visual design: consistent typography, spacing, margins, and section hierarchy.
- Avoid rendering issues: clipped text, overlapping elements, broken tables, black squares, or unreadable glyphs.
- Charts, tables, and images must be sharp, aligned, and clearly labeled.
- Use ASCII hyphens only. Avoid U+2011 and other Unicode dashes.
- Citations and references must be human-readable; never leave tool tokens or placeholder strings.

## Final Checks

- Do not deliver until the latest PNG inspection shows zero visual or formatting defects.
- Confirm headers, footers, page numbering, and section transitions look polished.
- Keep intermediate files organized or remove them after final approval.

## Final response

### Final Response Citations

- **Create/edit:** for created or edited PDFs, cite each final deliverable exactly once with `purpose="output"`, in its own paragraph. Briefly describe the result without repeating its filename, path, or link. Never put output directives inside prose or list items.
- **Q&A and summaries:** Every file whose contents you summarize or use to support an answer MUST receive a `:codex-file-citation{...}` with `purpose="source"` in the final response. Use the source citation in place of the filename, wherever the filename would appear. Do not write the filename separately and append its citation at the end. Files merely inspected but not used in the answer need no citation. Do not emit output citations for unchanged files or read-only answers.

- Emit `:codex-file-citation{...}` directly, without backticks, code fences, or a Markdown-link wrapper. Use verified targets only. No need to cite or reference intermediate work.

For file citations, set `path` to the verified absolute file path on the task host. Omit `mode`.

Some illustrative examples, real responses use verified targets outside code fences.

```text
:codex-file-citation{path="/absolute/path/review.pdf" purpose="output"}
```

```text
The review of :codex-file-citation{path="/absolute/path/review.pdf" purpose="source"} is due Friday.
```


### Additional Citation Guidance

For PDF Q&A, inspect complete relevant pages and preserve material headings, table/figure labels, footnotes, sources, and sample sizes. PDF citations support only plain file citations; do not add `artifact_kind`, `page_number`, or other locators.
