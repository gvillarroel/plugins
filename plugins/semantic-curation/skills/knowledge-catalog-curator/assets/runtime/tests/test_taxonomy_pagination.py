from io import BytesIO
from itertools import groupby

from pypdf import PdfReader
from report_navigation import flat_outline

from test_domain_report import approved_fixture

from knowledge_catalog.domain_report import build_domain_report
from knowledge_catalog.domain_report_diagrams import structure_diagrams


def conservation_register():
    rows = []

    def category(key, title, parent=None):
        rows.append({
            "domain_id": "conservation", "kind": "taxonomy", "id": key, "title": title,
            "description": f"Register entry {key}.",
            "evidence": {"relation": "broader", "target_id": parent} if parent else {},
        })

    category("treatments", "Collection treatments")
    category("materials", "Object materials")
    prefix = ("Multi-layer photographic collection storage and conservation inspection " * 7)[:476].strip()
    for k, title in (("paper", "Acidity inspection"), ("film", "Hydrolysis inspection")):
        category(k, f"{prefix} {title}", "treatments")
        category(f"{k}-measure", f"{title} procedure", k)
        category(f"{k}-reading", f"{title} reading", f"{k}-measure")
    for i in range(23):
        category(f"material-{i:02d}", f"Material family {i:02d}", "materials")
    return {
        "domain": {"id": "conservation", "title": "Conservation", "revision": 7, "status": "draft"},
        "hierarchy": {"parent": None, "subdomains": []}, "items": rows,
    }


def text_positions(page):
    positions = []

    def visit(text, cm, tm, font, size):
        if text.strip():
            positions.append((cm[0] * tm[4] + cm[2] * tm[5] + cm[4],
                              cm[1] * tm[4] + cm[3] * tm[5] + cm[5], text.strip()))

    page.extract_text(visitor_text=visit)
    return positions


def test_taxonomy_and_manual_terms_share_one_glossary_in_a_domain_without_a_topic():
    snapshot = conservation_register()
    snapshot["items"] = [r for r in snapshot["items"] if r["id"] in {"materials", "material-00"}]
    snapshot["items"].append({"kind": "glossary", "id": "mount", "title": "Mount",
                              "domain_id": "conservation", "description": "A support for an object."})
    pdf = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    at = next(i for i, row in enumerate(pdf.outline) if not isinstance(row, list) and row.title == "Glossary")
    assert [entry.title for entry in pdf.outline[at + 1]] == ["Taxonomy definitions", "Catalog terms"]
    all_text = " ".join(" ".join(p.extract_text().split()) for p in pdf.pages)
    assert "This is a narrower classification within Object materials." in all_text
    assert "Its narrower classifications include Material family 00." in all_text
    assert "A support for an object." in all_text


def test_full_long_sibling_titles_link_to_their_own_definition_on_all_chart_levels():
    snapshot = conservation_register()
    records = {row["id"]: row for row in snapshot["items"]}
    reader = PdfReader(BytesIO(build_domain_report(approved_fixture(snapshot))))
    page_ids = {page.indirect_reference.idnum: i for i, page in enumerate(reader.pages)}
    sections = {anchor.title: reader.get_destination_page_number(anchor) for anchor in flat_outline(reader)}
    positions = [text_positions(page) for page in reader.pages]
    found = set()
    glossary_page = sections["Glossary"]
    glossary_y = next(y for _, y, text in positions[glossary_page] if text == "Glossary")
    for number in range(sections["Taxonomy map"], glossary_page + 1):
        for ref in reader.pages[number].get("/Annots", []):
            link = ref.get_object()
            if "/Dest" not in link or link["/Dest"][1] != "/XYZ":
                continue
            x1, y1, x2, y2 = link["/Rect"]
            if number == glossary_page and y1 < glossary_y:
                continue  # Linked prose beneath the glossary heading is outside the chart.
            box = [s for x, y, s in positions[number] if x1 - 1 <= x <= x2 and y1 - 1 <= y <= y2]
            words = "".join("".join(box).split())
            if not words:
                continue
            dest = link["/Dest"]
            target = positions[page_ids[dest[0].idnum]]
            following = [s for x, y, s in target if 49 < x < 51 and y < float(dest[3])]
            marker = next((s for s in following if s.startswith("Register entry ")), "")
            if marker:
                key = marker.removeprefix("Register entry ").removesuffix(".")
                assert words == "".join(records[key]["title"].split())
                found.add(key)
    assert found == set(records)


def test_sheet_boundaries_keep_small_sibling_groups_together():
    branches = [("Large division", [f"Kind {i}" for i in range(13)]),
                ("Small division", ["One", "Two", "Three", "Four"])]
    charts = list(structure_diagrams("Museum", branches))
    assert [[(k, len(list(v))) for k, v in groupby(chart.rows, key=lambda r: r[1])] for chart in charts] == [
        [("Large division", 13)], [("Small division", 4)],
    ]
    chart, = structure_diagrams("Museum", [("First", ["one", "two"]), ("Second", ["a", "b", "c"])])
    first, rest = chart.split(480, 130)
    assert {r[1] for r in first.rows} == {"First"}
    assert {r[1] for r in rest.rows} == {"Second"}
