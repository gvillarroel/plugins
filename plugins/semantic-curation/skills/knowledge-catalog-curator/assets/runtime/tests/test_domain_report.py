from collections import defaultdict
from copy import deepcopy
from io import BytesIO

import pytest
from pypdf import PdfReader
from report_navigation import flat_outline
from reportlab.platypus import SimpleDocTemplate

from knowledge_catalog.domain_report import _register_fonts, build_domain_report
from knowledge_catalog.domain_report_diagrams import evidence_diagrams
from knowledge_catalog.domain_report_examples import taxonomy_views
from knowledge_catalog.domain_report_rdf import RDFPanel


def snapshot(items=()):
    return {
        "domain": {"id": "tools", "title": "Tools <&>", "revision": 3, "status": "draft"},
        "hierarchy": {"parent": None, "subdomains": []},
        "items": list(items),
    }


def record(kind, id_, title, **fields):
    return {"domain_id": "tools", "kind": kind, "id": id_, "title": title, **fields}


@pytest.mark.parametrize("edition", ["approved", "pending_changes"])
def test_quoted_math_operators_survive_pdf_extraction(edition):
    from reportlab.pdfbase import pdfmetrics
    from knowledge_catalog.domain_report import MATH

    quote = "The study gives f\u2061(x) = x⋅y⋯z."
    url = "https://example.org/paper"
    data = snapshot([
        record("source", "paper", "Research article", reference=url, document={"url": url, "sha256": "a" * 64}),
        record("context", "method", "Study method", description="The authors record a product.",
               evidence=dict(source_id="paper", sha256="a" * 64, locator="Methods", quote=quote)),
    ])
    selected = approved_fixture(data) if edition == "approved" else data
    doc = PdfReader(BytesIO(build_domain_report(selected, approval_filter=edition)))
    text = "\n".join(page.extract_text() for page in doc.pages)
    assert quote in text and "\x00" not in text
    face = pdfmetrics.getFont(MATH).face
    assert face.charWidths[0x2061] == 0
    assert all(face.charToGlyph[c] != 0 and face.charWidths[c] > 0 for c in (0x22C5, 0x22EF))


def approved_fixture(data, pending=()):
    from knowledge_catalog.domain_approval import _summary, content_review

    if any(r.get("domain_id") != data["domain"]["id"] for r in data["items"]):
        return data
    entries = content_review({k: v for k, v in data.items() if k != "content_review"})["entries"]
    for key, row in entries.items():
        row["status"] = "pending" if key in pending else "approved"
    return {**{k: v for k, v in data.items() if k != "approval_delta"},
            "content_review": _summary(data["domain"], entries, data["domain"]["revision"])}


def test_source_and_diagram_use_scoped_evidence_and_clickable_safe_links():
    items = [
        record("source", "docs", "Technical guide", reference="https://example.org/docs"),
        record("source", "plain", "Internal note", reference="file:///private/record"),
        record("taxonomy", "category", "Agents"),
        record(
            "taxonomy",
            "product",
            "Example product",
            subtype="Product profile",
            description="An editable record with accents: café.",
            evidence={
                "relation": "broader",
                "target_id": "category",
                "source_id": "docs",
                "locator": "#agents",
                "quote": 'Literal <script> & "example".',
                "sha256": "a" * 64,
            },
        ),
    ]
    data = snapshot(items)
    raw = build_domain_report(approved_fixture(data), include_specimens=True)
    assert build_domain_report(approved_fixture(data), include_specimens=True) == raw
    doc = PdfReader(BytesIO(raw))
    text = "\n".join(page.extract_text() for page in doc.pages)
    for label in (
        "Tools <&>",
        "Taxonomy map",
        "Example product",
        "Product profiles",
        "Agents",
        "café",
        'Literal <script> & "example".',
        "Source 02",
        "#agents",
        "Source register",
    ):
        assert label in " ".join(text.split())
    annotations = [annot.get_object() for page in doc.pages for annot in page.get("/Annots", [])]
    assert {a["/A"]["/URI"] for a in annotations if "/A" in a} == {"https://example.org/docs"}
    assert any("/Dest" in a for a in annotations)
    assert any(entry.title == "Taxonomy map" for entry in flat_outline(doc))


def test_empty_domain_has_one_page_and_foreign_items_are_rejected():
    pdf = PdfReader(BytesIO(build_domain_report(snapshot())))
    assert len(pdf.pages) == 1
    assert "This revision has no records." in pdf.pages[0].extract_text()
    assert not any(entry.title == "Feature comparison" for entry in flat_outline(pdf))
    with pytest.raises(ValueError, match="outside the selected domain"):
        build_domain_report(snapshot([record("taxonomy", "t", "Foreign", domain_id="other")]))
    with pytest.raises(ValueError, match="outside the selected domain"):
        hidden = record("taxonomy", "x", "Foreign comparison", domain_id="other", subtype="Comparison dimension")
        build_domain_report(snapshot([hidden]))


def test_reader_starts_with_cited_context_then_maps_and_preserves_direct_graph_links():
    proof = dict(source_id="guide", locator="p8", quote="The city runs a collection centre.")
    classification = dict(relation="is_a", target_id="place", **proof)
    data = snapshot([
        record("context", "reader", "Municipal collections", description="Residents can use a collection centre.", evidence=proof),
        record("source", "guide", "Collection guide", reference="https://example.org/collection"),
        record("ontology", "place", "Collection place", description="A place where residents bring waste."),
        record("ontology", "centre", "Collection centre", description="A staffed collection place.", evidence=classification),
        record("taxonomy", "material", "Material", subtype="Classification axis"),
        record("taxonomy", "card", "Cardboard", subtype="Classification value", evidence={"relation": "broader", "target_id": "material"}),
        record("taxonomy", "named", "Private product label", subtype="Product profile", evidence={"relation": "broader", "target_id": "material"}),
    ])
    data["catalog_class_witnesses"] = {"centre": classification}
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(data))))
    outlines = {ref.title: pdf.get_destination_page_number(ref) for ref in flat_outline(pdf)}
    pages = [page.extract_text() for page in pdf.pages]
    assert outlines["Domain context"] == 0 and "The city runs a collection centre." in pages[0]
    assert all("Tools <&> · Domain report" in page for page in pages)
    assert [outlines[t] for t in ("Domain map", "Taxonomy map", "Ontology connections")] == [1, 2, 3]
    assert all("Private product label" not in page for page in pages)
    assert all(term not in outlines for term in ("Ontology graph index", "Connected groups in the ontology"))
    assert sum(page.count("Municipal collections") for page in pages) == 1
    graph = pdf.pages[outlines["Ontology connections"]]
    targets = {a.get_object()["/Dest"][0].idnum for a in graph.get("/Annots", []) if "/Dest" in a.get_object()}
    definition = next(p for p in pdf.pages if "A staffed collection place." in p.extract_text())
    assert definition.indirect_reference.idnum in targets


def test_opening_table_uses_scoped_approval_totals_for_definitions_context_and_sources():
    data = snapshot([
        record("context", "established", "Recorded context"),
        record("context", "change", "Proposed context"),
        record("source", "one", "First source"),
        record("source", "two", "Second source"),
        record("glossary", "word", "Proposed term"),
    ])
    data = approved_fixture(data, ["record/context/change", "record/glossary/word"])
    reader = PdfReader(BytesIO(build_domain_report(data)))
    opening = " ".join(reader.pages[0].extract_text().split())
    assert "Review status Definitions Context · Partially approved Sources Approved 0 1 2 Pending 1 1 0" in opening
    assert "Proposed context" not in opening and "Proposed term" not in opening


def test_technical_class_graph_opens_the_report_and_links_to_map_definitions_and_sources():
    items = [
        record("taxonomy", "manual", "Reference works"),
        record("source", "guide", "Worker manual", reference="https://example.org/workers"),
        record("ontology", "worker", "Worker", description="An environment where agent tools execute."),
        record(
            "ontology", "managed", "Managed worker", description="The vendor operates the compute.",
            evidence={"relation": "is_a", "target_id": "worker", "source_id": "guide",
                      "locator": "#managed", "quote": "Vendor runs the worker."},
        ),
        record("ontology", "customer", "Customer worker", description="The customer operates the compute.",
               evidence={"relation": "is_a", "target_id": "worker"}),
    ]
    data = snapshot(items)
    data["catalog_class_witnesses"] = {"managed": dict(items[3]["evidence"])}
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(data), include_specimens=True)))
    assert [entry.title for entry in pdf.outline[:3]] == ["Domain context", "Ontology connections", "Domain map"]
    graph = pdf.pages[pdf.get_destination_page_number(pdf.outline[1])]
    domain_map = pdf.pages[pdf.get_destination_page_number(pdf.outline[2])]
    front = " ".join(graph.extract_text().split())
    text = " ".join(" ".join(page.extract_text().split()) for page in pdf.pages)
    assert pdf.get_destination_page_number(pdf.outline[0]) == 0
    assert "Tools <&>" in pdf.pages[0].extract_text() and "Domain map" in front
    assert pdf.get_destination_page_number(pdf.outline[1]) == 1
    for detailed in ("The vendor operates the compute.", "The customer operates the compute."):
        assert detailed not in front and detailed in text
    for named_class in ("Worker", "Managed worker", "Customer worker"):
        assert named_class in text
    front_destinations = [ref.get_object()["/Dest"][0].idnum for ref in graph.get("/Annots", [])
                          if "/Dest" in ref.get_object()]
    assert front_destinations
    actual_pages = {page.indirect_reference.idnum for page in pdf.pages}
    assert set(front_destinations) <= actual_pages
    assert text.index("Domain map") < text.index("Class definitions") < text.index("Source register")
    assert "Reference works" in text and "Source register" in text
    assert "#managed" in text and "Vendor runs the worker." in text
    graph_text = " ".join(graph.extract_text().split())
    assert "Catalog classes" in graph_text and "Ontology connections" in graph_text
    assert graph_text.count("is a") == 1 and "Open RDF graph" in domain_map.extract_text()
    assert "Customer worker" not in graph_text
    assert "Graph omissions" in domain_map.extract_text() and "Customer worker" in domain_map.extract_text()
    reader = PdfReader(BytesIO(build_domain_report(approved_fixture(data))))
    omissions = next(d for d in flat_outline(reader) if d.title == "Orphan concepts")
    page = reader.pages[reader.get_destination_page_number(omissions)]
    assert page.extract_text().split("Orphan concepts\n")[-1].strip() == "Customer worker — The customer operates the compute."
    target, = [p for p in reader.pages if "The customer operates the compute." in p.extract_text()
               and p.indirect_reference.idnum != page.indirect_reference.idnum]
    assert target.indirect_reference.idnum in {a.get_object()["/Dest"][0].idnum
        for a in page.get("/Annots", []) if "/Dest" in a.get_object()}
    assert "A graph connection requires" not in page.extract_text()
    assert domain_map.indirect_reference.idnum in front_destinations
    assert any(
        ref.get_object()["/Dest"][0].idnum == page.indirect_reference.idnum
        for page in pdf.pages if "Class definitions" in page.extract_text()
        for ref in graph.get("/Annots", [])
    )
    data["items"] = items[:-1]
    one_edge = PdfReader(BytesIO(build_domain_report(approved_fixture(data), include_specimens=True)))
    assert all(s.title != "Connected groups in the ontology" for s in flat_outline(one_edge))
    assert "2 visible classes · 1 sourced relationship" in one_edge.pages[one_edge.get_destination_page_number(one_edge.outline[2])].extract_text().splitlines()
    assert "2 visible concepts · 1 directed relationship across this graph" in one_edge.pages[one_edge.get_destination_page_number(one_edge.outline[1])].extract_text().splitlines()


def test_taxonomy_perspectives_require_the_reviewed_topic_and_its_recorded_families():
    topic = {
        "id": "harness-architecture", "label": "Agent harness architecture and operating models",
        "schema_reviewed": True, "subtype_branches": [({"id": "runner"}, [{"id": "customer-worker"}])],
    }
    roots = [{"id": "execution-host-operator"}]
    perspectives = taxonomy_views("harnesses", [topic], roots)
    assert perspectives["types"]["label"] == "Architecture"
    assert perspectives["classifications"]["label"] == "Operating models"
    assert taxonomy_views("other", [topic], roots) is None
    assert taxonomy_views("harnesses", [{**topic, "label": "A different topic"}], roots) is None
    assert taxonomy_views("harnesses", [topic, dict(topic, id="independent")], roots) is None
    assert taxonomy_views("harnesses", [topic], [*roots, {"id": "new-domain-branch"}]) is None


def test_old_or_changed_class_citations_and_self_links_stay_in_editorial_records():
    genuine = {"relation": "is_a", "target_id": "parent", "source_id": "guide",
               "locator": "#classification", "quote": "The child belongs to the parent."}
    reflexive = {**genuine, "target_id": "loop"}
    data = snapshot([
        record("source", "guide", "Classification guide"),
        record("ontology", "parent", "Parent"),
        record("ontology", "child", "Child", evidence={**genuine, "quote": "Changed quotation."}),
        record("ontology", "loop", "Reflexive type", evidence=reflexive),
    ])
    data["catalog_class_witnesses"] = {"child": genuine, "loop": reflexive}
    for report_input in (data, {k: v for k, v in data.items() if k != "catalog_class_witnesses"}):
        doc = PdfReader(BytesIO(build_domain_report(approved_fixture(report_input), include_specimens=True)))
        sections = {e.title: doc.get_destination_page_number(e) for e in flat_outline(doc)}
        assert "Ontology connections" not in sections
        page = doc.pages[sections["Graph omissions"]]
        assert "3 concepts omitted." in page.extract_text()
        assert all(title in page.extract_text() for title in ("Parent", "Child", "Reflexive type"))
        assert "Changed quotation." in doc.pages[sections["Class definitions"]].extract_text()


def test_atlas_bookmark_and_index_lead_to_disconnected_components_on_the_same_sheet():
    items = [record("source", "directory", "Holdings directory")]
    witnesses = {}
    for i in range(7):
        parent, child = f"collection-{i}", f"archive-{i}"
        edge = dict(relation="is_a", target_id=parent, source_id="directory", locator=f"p{i}", quote="An archive.")
        items.extend([record("ontology", parent, f"Collection {i}"), record("ontology", child, f"Archive {i}", evidence=edge)])
        witnesses[child] = edge
    data = {**snapshot(items), "catalog_class_witnesses": witnesses}
    doc = PdfReader(BytesIO(build_domain_report(approved_fixture(data), include_specimens=True)))
    headings = {b.title: doc.get_destination_page_number(b) for b in flat_outline(doc)}
    index = doc.pages[headings["Ontology graph index"]]
    merged = [(name, doc.pages[page]) for name, page in headings.items() if " · " in name and "Archive" in name]
    assert len(merged) == 2
    targets = {a.get_object()["/Dest"][0].idnum for a in index.get("/Annots", [])}
    directory = doc.pages[headings["Connected groups in the ontology"]]
    assert directory.indirect_reference.idnum in targets
    assert "14 concepts form 7 groups" in directory.extract_text()
    assert all(f"Archive {i} → is a → Collection {i}" in directory.extract_text() for i in range(7))
    entries = index.extract_text().splitlines()
    for title, panel in merged:
        assert panel.indirect_reference.idnum in targets
        start = next(i for i, entry in enumerate(entries) if entry.endswith(title))
        entry = " ".join(entries[start:start + 2])
        drawn = [name for name in panel.extract_text().splitlines() if name.startswith(("Archive ", "Collection "))]
        assert len(drawn) >= 4
        assert all(name in entry for name in drawn)


def test_component_directory_continues_and_distinguishes_same_named_groups():
    items = [record("source", "directory", "Field guide")]
    witnesses = {}
    for i in range(42):
        a, b = f"child-{i}", f"parent-{i}"
        relation = dict(relation="is_a", target_id=b, source_id="directory", locator=f"row-{i}", quote="Subtype.")
        items.extend([record("ontology", b, "Collection"), record("ontology", a, "Local archive", evidence=relation)])
        witnesses[a] = relation
    data = {**snapshot(items), "catalog_class_witnesses": witnesses}
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(data), include_specimens=True)))
    start = next(pdf.get_destination_page_number(d) for d in flat_outline(pdf) if d.title == "Connected groups in the ontology")
    pages = [p.extract_text() for p in pdf.pages[start:]]
    contents = " ".join(" ".join(t.split()) for t in pages)
    assert sum("Example relationship" in text for text in pages) >= 2
    for i in range(42):
        assert f"Subject ID · child-{i} Object ID · parent-{i}" in contents
    assert contents.count("Local archive → is a → Collection") == 42


def test_graph_draws_distinct_labeled_paths_and_arrowheads_for_loops_and_parallel_triples():
    _register_fonts()
    nodes = {key: {"label": key} for key in ("Client", "Tool")}
    edges = [
        {"id": str(i), "from_id": a, "predicate": p, "to_id": b}
        for i, (a, p, b) in enumerate([
            ("Client", "calls", "Tool"), ("Tool", "responds_to", "Client"),
            ("Client", "discovers", "Tool"), ("Client", "delegates_to", "Client"),
        ])
    ]
    panel = {"node_ids": list(nodes), "focus_id": "Client", "portals": {}}
    output = BytesIO()
    SimpleDocTemplate(output).build([RDFPanel(panel, nodes, edges, {}, {}, {})])
    page = PdfReader(output).pages[0]
    text = " ".join(page.extract_text().split())
    assert all(e["predicate"].replace("_", " ") in text for e in edges)
    operations = page.get_contents().operations
    paths = [tuple(operands) for i, (operands, op) in enumerate(operations)
             if op == b"c" and operations[i - 1][1] == b"m" and operations[i + 1][1] == b"S"]
    assert len(set(paths)) == len(edges)
    operators = [op for _, op in operations]
    assert sum(operators[i:i + 5] == [b"m", b"l", b"l", b"h", b"f*"] for i in range(len(operators))) == len(edges)


def test_report_omits_feature_records_and_evidence_but_keeps_the_catalog_snapshot():
    ordinary = record(
        "taxonomy", "product", "Tool alpha", subtype="Product profile",
        description="Tool alpha supports an interactive session.",
        evidence={"source_id": "guide", "quote": "Work on an interactive task."},
    )
    family = record("taxonomy", "hosting", "Hosting choices", subtype="Comparison family")
    dimension = record("taxonomy", "runtime", "Available runtimes", subtype="Comparison dimension",
                       evidence={"relation": "broader", "target_id": "hosting"})
    assessment = record(
        "taxonomy", "finding", "Trial worker", description="A product-specific restriction.",
        assessment={"state": "conditional", "subject_id": "product"},
        evidence={"relation": "broader", "target_id": "runtime", "source_id": "trial-guide",
                  "locator": "#trial", "quote": "Restricted to the trial tier."},
    )
    dormant = record("taxonomy", "pending", "Unassessed feature", subtype="Comparison dimension")
    tagged_only = record("taxonomy", "manual-fact", "Tagged assertion", subtype="Feature assessment")
    items = [ordinary, family, dimension, assessment, dormant, tagged_only,
             record("source", "guide", "Worker manual", document={"url": "https://example.org/guide"}),
             record("source", "trial-guide", "Trial worker guide", document={"url": "https://example.org/trial"}),
             record("context", "reader", "Legacy screenshot guide", description="Open Compare features to continue.")]
    data = snapshot(items)
    data["domain"]["description"] = "The feature matrix identifies supported products."
    before = deepcopy(data)
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(data))))
    text = " ".join(" ".join(page.extract_text().split()) for page in pdf.pages)
    assert "Tool alpha" not in text and "Worker manual" in text
    assert "Feature comparison" not in text and "Evidence by product" not in text
    for omitted in (ordinary["description"], ordinary["evidence"]["quote"], "Trial worker guide",
                    "Legacy screenshot guide", data["domain"]["description"]):
        assert omitted not in text
    for item in (family, dimension, assessment, dormant, tagged_only):
        assert item["title"] not in text
    assert assessment["description"] not in text and assessment["evidence"]["quote"] not in text
    assert data == before


def test_large_branch_and_long_record_text_paginate_without_loss():
    root = record("ontology", "root", "Model")
    items = [root, record("source", "guide", "Classification guide", reference="https://example.org/classes")]
    for i in range(61):
        items.append(
            record(
                "ontology",
                f"type-{i}",
                f"Distinct model {i:02d}",
                description=("A long class definition. " * 155 + "Complete definition.") if i == 0 else "",
                evidence={"relation": "is_a", "target_id": "root", "source_id": "guide",
                          "quote": f"Distinct model {i:02d} is a Model.", "locator": f"#type-{i}"},
            )
        )
    items.append(
        record("context", "context", "Long context", description=("long text " * 440) + "End marker.")
    )
    data = snapshot(items)
    data["catalog_class_witnesses"] = {row["id"]: dict(row["evidence"]) for row in items if row.get("evidence")}
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(data))))
    text = "\n".join(p.extract_text() for p in pdf.pages)
    assert len(pdf.pages) > 3
    graph_pages = [p for p in pdf.pages if "GRAPH " in p.extract_text() and "is a" in p.extract_text().splitlines()]
    assert len(graph_pages) > 1
    assert sum(p.extract_text().splitlines().count("is a") for p in graph_pages) == 61
    assert graph_pages[1].indirect_reference.idnum in {
        ref.get_object()["/Dest"][0].idnum for ref in graph_pages[0]["/Annots"]
    }
    assert all(f"Distinct model {i:02d}" in text for i in range(61))
    assert "Complete definition." in " ".join(text.split())
    assert "End marker." in text


def test_evidence_diagram_prints_subject_states_with_distinct_absent_and_unknown_ink():
    observations = [
        ("Alpha", [("Worker", "present"), ("Router", "conditional")]),
        ("Beta", [("Worker", "absent"), ("Router", "unknown")]),
        ("Gamma", [("Worker", "conflict")]),
    ]
    output = BytesIO()
    SimpleDocTemplate(output).build(list(evidence_diagrams(observations)))
    page = PdfReader(output).pages[0]
    text = " ".join(page.extract_text().split())
    for card in ("Alpha Worker Present Router Conditional", "Beta Worker Absent Router Unknown",
                 "Gamma Worker Conflicting"):
        assert card in text

    # The word in the legend and the word on the card have independent source PDF paint operations.
    # Compare the actual card ink so a change that turns every status grey is caught.
    inks = defaultdict(set)
    stack = []
    ink = (0, 0, 0)
    for args, op in page.get_contents().operations:
        if op == b"q":
            stack.append(ink)
        elif op == b"Q":
            ink = stack.pop()
        elif op == b"rg":
            ink = tuple(float(v) for v in args)
        elif op == b"Tj":
            inks[str(args[0])].add(ink)
    for status in ("Present", "Absent", "Unknown"):
        assert len(inks[status] - {(0, 0, 0)}) == 1
    assert len(set.union(*(inks[s] - {(0, 0, 0)} for s in ("Present", "Absent", "Unknown")))) == 3
