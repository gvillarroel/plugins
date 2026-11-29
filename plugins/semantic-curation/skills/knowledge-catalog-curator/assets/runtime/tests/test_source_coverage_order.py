import pytest
from test_domain_ontology import apply, create_domain, documents, revision, stage

from knowledge_catalog.domain_ontology_tools import _ordered_sources, ontology_tools
from knowledge_catalog.domains import DomainStore


def test_measured_share_breaks_ties_by_size_then_record_and_leaves_unknown_out():
    def row(key, cited, captured, status="analyzed"):
        return dict(source_id=key, sha256="a"*64, cited_passage_count=cited, passage_count=captured, status=status)

    rows = [row("short",1,2), row("mirror-z",2,4), row("zero",0,100,"no_evidence"), row("mirror-a",2,4),
            row("sparse",1,382), row("uncaptured",0,0), row("manual",0,12,"unavailable"),
            row("ignored",0,12,"out_of_scope"), row("pending",0,12,"pending"), row("inconsistent",3,2),
            {"source_id":"legacy","status":"analyzed","sha256":"a"*64}]
    ranked, scope = _ordered_sources(rows, "lowest_citation_share")
    assert [r["source_id"] for r in ranked] == ["zero","sparse","mirror-a","mirror-z","short"]
    assert scope == {"order":"lowest_citation_share","assigned":11,"measured":5,"unranked":6}
    assert _ordered_sources(rows, None)[0] == rows


def test_reader_ranks_the_whole_versioned_topic_then_pages_without_crossing_owners(tmp_path):
    store = DomainStore(tmp_path / "catalog.db")
    create_domain(store)
    store.semantic._save_web_pages("tools", revision(store), documents())
    read = ontology_tools(store)[-1]
    stage(store)
    topic = "task-runtimes"
    rev = apply(store)["analysis_revision"]
    args = dict(domain_id="tools",topic_id=topic,revision=rev,view="sources")
    defaults = read(**args)
    assert [r["source_id"] for r in defaults["rows"]] == [r["source_id"] for r in read(**args,source_order="inventory")["rows"]]
    pages = [read(**args,source_order="lowest_citation_share",offset=i,limit=1) for i in range(3)]
    assert [r["rows"][0]["source_id"] for r in pages] == ["alpha-mirror","alpha-reference","beta-reference"]
    assert all(r["source_coverage"]["assigned"]==4 and r["total"]==3 for r in pages)
    assert [r["next_offset"] for r in pages] == [1,2,None]
    assert pages[0]["rows"][0]["sha256"] == pages[1]["rows"][0]["sha256"]
    assert read(**args,source_order="lowest_citation_share",offset=3)["rows"] == []
    with pytest.raises(ValueError,match="sources view"):
        read("tools",topic,view="graph",source_order="lowest_citation_share")
    store.request_domain("archive","Archive")
    other = read("archive",topic,view="sources",source_order="lowest_citation_share")
    assert other["rows"]==[] and other["source_coverage"]["assigned"]==0
    with pytest.raises(ValueError,match="no analysis"):
        read("archive",topic,view="sources",source_order="lowest_citation_share",revision=rev)
