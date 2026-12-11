import asyncio
import hashlib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from citations import _document_match
from google_witness import read_witness
from test_google_content import snapshot


class Document:
    def __init__(self, paragraphs):
        self.snapshot = snapshot()
        self.paragraphs = paragraphs
        self.text = "\n\n".join(t for _, t in paragraphs)
        self.sha = hashlib.sha256(self.text.encode()).hexdigest()
        self.table = f"//bigquery.googleapis.com/projects/my-catalog/datasets/{self.snapshot['dataset']}/tables/documents"
        self.calls = []
        self.transform = lambda rows: rows

    async def query(self, project, region, sql, parameters):
        self.calls.append(sql)
        assert project == self.snapshot["project"] and region == self.snapshot["location"]
        assert f"FROM `{project}.{self.snapshot['dataset']}.documents`" in sql and "INSTR(passage.text, @quote, 1, 2)" in sql
        args = {p["name"]: p["parameterValue"]["value"] for p in parameters}
        assert args["domain_id"] == self.snapshot["id"] and int(args["revision"]) == self.snapshot["revision"]
        assert args["source_id"] == "manual" and args["sha256"] == self.sha
        quote, locator = args["quote"], args["locator"]
        row = dict(domain_id=self.snapshot["id"], revision=self.snapshot["revision"], source_id="manual", sha256=self.sha,
                   url="https://example.test/captured", version_count=1, actual_sha256=self.sha, text_length=len(self.text),
                   passage_count=len(self.paragraphs), valid_locators=len({loc for loc,t in self.paragraphs if loc and t}),
                   locator_offset=None, locator_length=None, first_pos=None, second_pos=None, excerpt=None)
        offset = 0
        for loc, body in self.paragraphs:
            if loc == locator:
                first = body.find(quote)
                second = body.find(quote, first+1) if first >= 0 else -1
                row.update(locator_offset=offset, locator_length=len(body), first_pos=first+1, second_pos=second+1)
                if first >= 0 and second < 0:
                    margin, display = int(args["margin"]), int(args["display"])
                    right = first + (display if len(quote)>display else len(quote)+margin)
                    row["excerpt"] = body[max(0,first-margin):right]
                break
            offset += len(body)+2
        return self.transform([row])

    async def page(self, name, args):
        assert name == "read_domain_document"
        start, stop = args["offset"], args["offset"]+args["limit"]
        parts, offset = [], 0
        for locator, text in self.paragraphs:
            left, right = max(start,offset), min(stop, offset+len(text))
            if left < right:
                parts.append(dict(locator=locator, offset=left, text=text[left-offset:right-offset]))
            offset += len(text)+2
        return dict(domain_id=self.snapshot["id"],domain_revision=self.snapshot["revision"],document_table=self.table,
                    document=dict(source_id="manual",sha256=self.sha,text_length=len(self.text)),passages=parts,
                    next_offset=stop if stop<len(self.text) else None)

    def read(self, quote, locator="target"):
        return asyncio.run(read_witness(self,self.snapshot,source_id="manual",sha256=self.sha,locator=locator,quote=quote))

    def paged(self, quote, locator):
        args = dict(domain_id=self.snapshot["id"], expected_revision=self.snapshot["revision"], source_id="manual", sha256=self.sha)
        # The workspace retains the paged algorithm after Google switches to a single query.
        answer = asyncio.run(_document_match(self.page, dict(workspace_document={"arguments":args}, locator=locator, quote=quote)))
        if "workspace_revision" in answer:
            answer.update(origin="google_snapshot", revision=answer.pop("workspace_revision"), document_table=self.table)
        return answer


@pytest.mark.parametrize("lead,quote,tail", [
    ("", "🧠", ""), ("a"*15880,"short","z"*220), ("a"*15955,"short","z"*220),
    ("a"*15920,"quote"*100,"z"*220), ("a"*16000,"y"*1200,"z"*220),
    ("a"*14850,"y"*1201,"z"*220), ("🚘"*30000, "ñ"*19000 + "終","Z"*300),
    ("e\u0301"*23999,"🤖e\u0301型\nnext", "z"*50),
    ("'", "“Semantics” and O'Brien", "漢字"),
], ids=["single", "left-boundary", "right-boundary", "across-page", "full-display", "truncated-display",
        "three-page-quotation", "unicode-offset", "quoted-text"])
def test_matches_the_paged_reader_byte_for_byte_across_unicode_and_page_boundaries(lead,quote,tail):
    doc = Document([("intro","Introduction 🛰"),("target",lead+quote+tail),("other",quote)])
    answer = doc.read(quote)
    assert len(doc.calls) == 1 and answer == doc.paged(quote,"target")
    assert answer["state"] == "verified" and answer["quote_offset"] == len(doc.paragraphs[0][1])+2+len(lead)
    assert len(answer["excerpt"]) <= 1440


@pytest.mark.parametrize("gap", [1, 59, 60, 61, 119])
def test_page_break_never_crops_context_available_within_the_cited_locator(gap):
    quote = "conditional result"
    lead = "x" * (16000 - gap - len(quote))
    doc = Document([("target", lead + quote + "y" * 200)])
    result = doc.read(quote)
    assert result == doc.paged(quote, "target")
    assert result["excerpt_offset"] == len(lead) - 120
    assert result["excerpt"] == "x" * 120 + quote + "y" * 120


@pytest.mark.parametrize("paragraphs,quote,locator,state", [
    ([("target","banana")],"ana","target","ambiguous_quotation"),
    ([("target","aaaaa")],"aaa","target","ambiguous_quotation"),
    ([("target","Cat, then cat")],"Cat","target","verified"),
    ([("target","forma e\u0301")],"forma é","target","quotation_mismatch"),
    ([("target","Some words"),("other","Only here")],"Only here","target","quotation_mismatch"),
    ([("other","Only here")],"here","absent","locator_missing"),
    ([("target","Actual paragraph")],"","","no_pinned_quotation"),
])
def test_exact_match_state_agrees_with_the_existing_reader(paragraphs,quote,locator,state):
    doc = Document(paragraphs)
    assert doc.read(quote,locator) == doc.paged(quote,locator)
    assert doc.read(quote,locator)["state"] == state


@pytest.mark.parametrize("bad", ["duplicate_document","duplicate_locator","empty_paragraph","scope","version","source",
                                 "header_digest","text_digest","bad_url","offset","quote","excerpt","overlap","out_of_range"])
def test_invalid_document_or_response_is_rejected_before_publishing_a_witness(bad):
    doc = Document([("target","An actual quote")]+([("target","another")] if bad=="duplicate_locator" else []))
    if bad=="empty_paragraph":
        doc=Document([("target",""),("other","text")])
    def corrupt(rows):
        if bad=="duplicate_document":
            return rows+rows
        field = {"scope":("domain_id","another"),"version":("revision",9),"source":("source_id","another"),
                 "header_digest":("sha256","a"*64),"text_digest":("actual_sha256","b"*64),"bad_url":("url","file://tmp/other"),
                 "offset":("locator_offset",1000),"quote":("first_pos",100),"excerpt":("excerpt","B wrong excerpt"),
                 "overlap":("second_pos",1),"out_of_range":("second_pos",999)}.get(bad)
        if field:
            rows[0][field[0]]=field[1]
        return rows
    doc.transform=corrupt
    with pytest.raises(ValueError):
        doc.read("actual")


def test_absent_capture_and_partial_permissions_are_distinct():
    doc = Document([("target","Actual paragraph")])
    doc.transform = lambda _: []
    answer = doc.read("Actual")
    assert answer["state"]=="pinned_version_missing" and answer["sha256"]==doc.sha and "document_table" not in answer
    def denied(_):
        raise RuntimeError("Permission denied.")
    doc.transform=denied
    with pytest.raises(RuntimeError,match="Permission denied"):
        doc.read("Actual")


def test_url_only_citation_never_runs_a_query_and_invalid_digest_never_enters_sql():
    doc = Document([("target","Raw text")])
    assert asyncio.run(read_witness(doc,doc.snapshot)) == {"state":"no_pinned_quotation"}
    with pytest.raises(ValueError,match="SHA-256"):
        asyncio.run(read_witness(doc,doc.snapshot,source_id="manual",sha256="wrong",locator="target",quote="Raw"))
    assert not doc.calls
