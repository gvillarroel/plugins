import asyncio
import base64
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_content import read_content, read_document


def run(coroutine):
    return asyncio.run(coroutine)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def snapshot(domain="science", rev=7, formal=False, index=True):
    fingerprint = digest(f"{domain}:contents:{rev}".encode())[:24]
    project, number, region = "my-catalog", "123456789", "us-central1"
    home = f"projects/{project}/locations/{region}"
    s = dict(id=domain, project=project, project_number=number, location=region, snapshot=fingerprint, revision=rev,
             dataset=f"kc_{domain.replace('-', '_')}_r{rev}_{fingerprint[:12]}",
             scope_mode="data_domain" if formal else "entry_group")
    if index:
        group_id = f"kc-{domain[:24].rstrip('-')}-r{rev}-{digest(f'{domain}/{rev}'.encode())[:20]}"
        s.update(entry_group=f"{home}/entryGroups/{group_id}", entry_group_uid="native-group-uid")
    if formal:
        binding = f"{home}/dataDomains/organizational-home"
        s.update(binding=binding, uid="formal-uid", assignment=f"{binding}/bindings/dataset-{fingerprint}",
                 assignment_uid="assignment-uid")
    return s


def version(s, value, status="pending", change="added", key="record/source/manual"):
    raw = packed(value) if value is not None else None
    return {"domain_id": s["id"], "revision": s["revision"], "content_key": key, "approval_status": status,
            "category": "source", "change": change, "label": "Manual", "description": "Documentation",
            "is_definition": True, "is_context": False, "approved_revision": 3 if status == "approved" else None,
            "value_json": raw, "content_sha256": digest(raw.encode()) if raw is not None else None}


def make_entry(s, row, encoding):
    canonical = lambda name: name.replace("/" + s["project"] + "/", "/" + s["project_number"] + "/", 1)
    table = f"//bigquery.googleapis.com/projects/{s['project']}/datasets/{s['dataset']}/tables/editorial_content_v1"
    group = canonical(s["entry_group"])
    rid = digest(packed([row["content_key"], row["approval_status"]]).encode())
    name = group + "/entries/record-" + rid
    data = {k: v for k, v in row.items() if k != "value_json" and v is not None}
    data.update(table_resource=table, domain_uid=s.get("uid", s["entry_group_uid"]),
                domain_resource=canonical(s.get("binding", group)), value_encoding=encoding)
    aspect_key = s["project_number"] + "." + s["location"] + ".kc-editorial-record-v1"
    source = {"resource": table, "displayName": "Manual", "system": "Knowledge Catalog Curator",
              "labels": {"kc_domain": s["id"], "kc_revision": str(s["revision"]), "approval_status": row["approval_status"]}}
    entry = {"name": name, "entryType": group.split("/entryGroups")[0] + "/entryTypes/kc-editorial-record-v1",
             "entrySource": source, "aspects": {aspect_key: {"data": data}}}
    entries = {name: entry}
    if row["value_json"] is not None:
        raw = row["value_json"].encode()
        data.update(value_sha256=digest(raw))
        if encoding == "json":
            data["value_data"] = row["value_json"]
        elif encoding == "gzip-base64":
            data["value_data"] = base64.b64encode(gzip.compress(raw)).decode("ascii")
        else:
            chunks = [raw[i:i + 65536] for i in range(0, len(raw), 65536)]
            data["value_data"] = packed({"parts": len(chunks), "bytes": len(raw), "part_bytes": 65536})
            for i, chunk in enumerate(chunks):
                child = deepcopy(entry)
                part = child["aspects"][aspect_key]["data"]
                child_name = group + f"/entries/value-{rid}-{i:07d}"
                child.update(name=child_name, parentEntry=name)
                child["entrySource"]["labels"]["kc_role"] = "value_part"
                part.update(value_encoding="base64-part-v1", value_sha256=digest(chunk),
                            value_data=base64.b64encode(chunk).decode("ascii"))
                entries[child_name] = child
    return entries


class Source:
    def __init__(self, s, rows=(), *, encoding="json"):
        self.s, self.rows = s, list(rows)
        self.gets, self.queries, self.entries = [], [], {}
        self.transform = lambda rows: rows
        if s.get("entry_group"):
            for row in rows:
                actual = encoding if row["value_json"] is not None else "no-value"
                self.entries.update(make_entry(s, row, actual))

    async def get(self, url, *, params=None):
        assert url.startswith("https://dataplex.googleapis.com/v1/") and params == {"view": "FULL"}
        self.gets.append(url)
        return self.entries[url.split("/v1/", 1)[1]]

    async def query(self, project, location, sql, parameters):
        vals = {p["name"]: int(p["parameterValue"]["value"]) if p["parameterType"]["type"] == "INT64"
                else p["parameterValue"]["value"] for p in parameters}
        self.queries.append((sql, vals))
        s = self.s
        assert (project, location) == (s["project"], s["location"])
        assert f"`{project}.{s['dataset']}.editorial_content_v1`" in sql
        assert "WHERE domain_id = @domain_id AND revision = @revision" in sql
        assert (vals["domain_id"], vals["revision"]) == (s["id"], s["revision"])
        rows = []
        for row in self.rows:
            if any(row[k] != vals[param] for param, k in (("status", "approval_status"), ("kind", "category"),
                           ("content_key", "content_key"), ("change", "change")) if param in vals):
                continue
            if "WHERE is_definition" in sql and not row["is_definition"]:
                continue
            key = row["content_key"]
            same = [r for r in self.rows if r["content_key"] == key]
            rows.append(dict(row, version_count=sum(r["approval_status"] == row["approval_status"] for r in same),
                             approved_versions=sum(r["approval_status"] == "approved" for r in same)))
        rows.sort(key=lambda r: (r["content_key"], r["approval_status"]))
        offset, size = vals["page_start"], vals["page_size"]
        return self.transform([dict(r, total=len(rows)) for r in rows[offset:offset + size]] or [{"total": len(rows)}])


def test_approved_and_pending_preserve_their_distinct_values_routes_and_stable_pages():
    s = snapshot()
    old = version(s, {"url": "https://old.example"}, "approved", None)
    proposal = version(s, {"url": "https://new.example"}, "pending", "modified")
    api = Source(s, [proposal, old])
    first = run(read_content(api, s, status="all", kind="definition", limit=1))
    second = run(read_content(api, s, status="all", kind="definition", limit=1, offset=first["next_offset"]))
    assert first["total"] == second["total"] == 2 and second["next_offset"] is None
    assert [p["rows"][0]["value"]["url"] for p in (first, second)] == ["https://old.example", "https://new.example"]
    assert first["rows"][0]["catalog_entry"] != second["rows"][0]["catalog_entry"]
    assert first["catalog_index"]["verified_page_records"] == 1 and "local_revision" not in first
    assert first["origin"] == "verified_bigquery_table" and first["scope_mode"] == "entry_group"
    only = run(read_content(api, s, status="pending", kind="source", change="modified", content_key=old["content_key"],
                            include_values=False))
    assert only["total"] == 1 and "value" not in only["rows"][0]
    sql, vals = api.queries[-1]
    for predicate in ("category = @kind", "change = @change", "approval_status = @status", "content_key = @content_key",
                      "LIMIT @page_size OFFSET @page_start", "COUNT(*) OVER (PARTITION BY content_key, approval_status)"):
        assert predicate in sql
    literal = "x' OR TRUE --"
    assert run(read_content(api, s, status="all", content_key=literal))["total"] == 0
    assert literal not in api.queries[-1][0] and api.queries[-1][1]["content_key"] == literal
    assert run(read_content(api, s, status="all", limit=1, offset=50))["total"] == 2


@pytest.mark.parametrize("bad", ["wrong_group", "wrong_revision", "wrong_project", "wrong_dataset", "wrong_binding"])
def test_invalid_scope_fails_before_a_query_or_get(bad):
    s = snapshot(formal=bad == "wrong_binding")
    if bad == "wrong_group":
        s["entry_group"] = snapshot("other-domain")["entry_group"]
    elif bad == "wrong_revision":
        s["revision"] += 1
    elif bad == "wrong_project":
        s["project"] = "bad`name"
    elif bad == "wrong_dataset":
        s["dataset"] = snapshot("other-domain")["dataset"]
    else:
        s["assignment"] = s["binding"] + "/bindings/another"
    api = Source(s)
    with pytest.raises(ValueError):
        run(read_content(api, s))
    assert not api.queries and not api.gets


@pytest.mark.parametrize("formal_index", [False, True])
def test_formal_binding_with_optional_native_index(formal_index):
    s = snapshot(formal=True, index=formal_index)
    old = version(s, {"approved": True}, "approved", None)
    gone = version(s, None, "pending", "deleted")
    result = run(read_content(Source(s, [old, gone]), s, status="pending"))
    assert result["binding"] == s["binding"] and result["assignment_uid"] == "assignment-uid"
    assert result["rows"][0]["change"] == "deleted" and result["rows"][0]["value"] is None
    assert ("catalog_entry" in result["rows"][0]) == formal_index
    assert ("catalog_index" in result) == formal_index


@pytest.mark.parametrize("mutate", [
    lambda row: row.update(domain_id="elsewhere"), lambda row: row.update(revision=8),
    lambda row: row.update(value_json='{"foreign":"value"}'), lambda row: row.update(version_count=2),
    lambda row: row.update(approved_versions=1), lambda row: row.update(category="taxonomy"),
    lambda row: row.update(content_key="record/source/other"),
])
def test_wrong_bigquery_row_never_makes_it_to_the_native_lookup(mutate):
    s = snapshot()
    row = version(s, {"sample": True})
    api = Source(s, [row])
    def corrupt(rows):
        mutate(rows[0])
        return rows
    api.transform = corrupt
    with pytest.raises(ValueError):
        run(read_content(api, s, status="pending", kind="source", content_key=row["content_key"]))
    assert not api.gets


@pytest.mark.parametrize("encoding", ["json", "gzip-base64", "catalog-parts-v1"])
def test_native_cross_check_compares_payload_even_with_valid_header_digest(encoding):
    s = snapshot()
    row = version(s, {"text": "x café 🐢" * 18000})
    api = Source(s, [row], encoding=encoding)
    assert run(read_content(api, s, status="pending", limit=1))["rows"][0]["value"]["text"].endswith("🐢")
    entry = list(api.entries.values())[-1]
    data = next(iter(entry["aspects"].values()))["data"]
    data["value_data"] = base64.b64encode(b"other").decode()
    with pytest.raises(ValueError):
        run(read_content(api, s, status="pending", limit=1))


def test_entry_identity_uses_its_group_even_if_two_domains_share_exact_keys():
    alpha, beta = snapshot("alpha"), snapshot("beta")
    ar, br = version(alpha, {"v": "alpha"}), version(beta, {"v": "beta"})
    a, b = Source(alpha, [ar]), Source(beta, [br])
    assert list(a.entries)[0].split("/")[-1] == list(b.entries)[0].split("/")[-1]
    a.entries[list(a.entries)[0]] = next(iter(b.entries.values()))
    with pytest.raises(ValueError, match="outside"):
        run(read_content(a, alpha, status="pending"))


def test_private_project_metadata_still_allows_a_proven_native_canonical_alias():
    s = snapshot()
    row = version(s, {"v": "alpha"})
    api = Source(s, [row])
    existing_get = api.get
    async def get_by_project_id(url, **kwargs):
        assert "/projects/my-catalog/" in url
        return await existing_get(url.replace("/projects/my-catalog/", "/projects/123456789/"), **kwargs)
    api.get = get_by_project_id
    private = {**s, "project_number": None}
    page = run(read_content(api, private, status="pending"))
    assert page["rows"][0]["value"] == {"v": "alpha"}
    assert page["rows"][0]["catalog_entry"].startswith(private["entry_group"] + "/entries/")
    # A self link that only echoes the ID does not authenticate the number in the linked type.
    entry = next(iter(api.entries.values()))
    entry["name"] = entry["name"].replace("projects/123456789/", "projects/my-catalog/", 1)
    with pytest.raises(ValueError, match="resourcemanager.projects.get"):
        run(read_content(api, private, status="pending"))


def test_verified_formal_assignment_can_read_bigquery_without_project_number():
    s = {**snapshot(formal=True, index=False), "project_number": None}
    row = version(s, {"v": 1})
    assert run(read_content(Source(s, [row]), s, status="pending"))["rows"][0]["value"] == {"v": 1}


class Documents:
    paragraphs = [("opening", "Hello 🐢"), ("next", "Research proceeds.")]
    flat = "\n\n".join(t for _, t in paragraphs)
    sha = digest(flat.encode())
    def __init__(self, s):
        self.s = s
        self.transform = lambda rows: rows

    async def query(self, project, location, sql, parameters):
        s = self.s
        assert f"`{project}.{s['dataset']}.documents`" in sql and location == s["location"]
        assert "AND source_id = @source_id AND sha256 = @sha256" in sql
        assert "TO_HEX(SHA256(document_text))" in sql and "ORDER BY pos" in sql
        assert "UNNEST(passages)" in sql and "TO_JSON_STRING(ARRAY(" in sql
        vals = {p["name"]: p["parameterValue"]["value"] for p in parameters}
        assert (vals["domain_id"], int(vals["revision"])) == (s["id"], s["revision"])
        if vals["source_id"] != "manual" or vals["sha256"] != self.sha:
            return []
        offset, end = int(vals["page_start"]), int(vals["page_end"])
        parts, cursor = [], 0
        for locator, text in self.paragraphs:
            left, right = max(offset, cursor), min(end, cursor + len(text))
            if left < right:
                parts.append(dict(locator=locator, offset=left, text=text[left - cursor:right - cursor]))
            cursor += len(text) + 2
        return self.transform([dict(domain_id=s["id"], revision=s["revision"], source_id="manual", sha256=self.sha,
                               actual_sha256=self.sha, text_length=len(self.flat), title="Notes", url="https://example.org",
                               language="en", fetched_at="2025-01-01", is_current=False, version_count=1, passage_count=2,
                               valid_locators=2, excerpts=json.dumps(parts))])


def test_historical_document_is_pinned_and_paged_in_unicode_offsets_without_workspace():
    s = snapshot(rev=5)
    api = Documents(s)
    first = run(read_document(api, s, source_id="manual", sha256=api.sha, limit=8))
    assert first["origin"] == "google_snapshot" and first["domain_revision"] == 5
    assert first["document_table"].endswith(s["dataset"] + "/tables/documents") and not first["document"]["current"]
    assert first["passages"] == [{"locator": "opening", "offset": 0, "text": "Hello 🐢"}]
    second = run(read_document(api, s, source_id="manual", sha256=api.sha, limit=30, offset=first["next_offset"]))
    assert second["next_offset"] is None and second["passages"][0]["offset"] == 9
    assert run(read_document(api, s, source_id="manual", sha256=api.sha, offset=99))["passages"] == []
    with pytest.raises(RuntimeError, match="does not contain"):
        run(read_document(api, s, source_id="manual", sha256="a" * 64))


@pytest.mark.parametrize("changes", [{"actual_sha256": "a" * 64}, {"source_id": "other"}, {"domain_id": "other"},
                                     {"revision": 9}, {"version_count": 2}, {"valid_locators": 1},
                                     {"url": "file:///workspace/manual"}, {"excerpts": '[{"locator":"x","offset":99,"text":"!"}]'}])
def test_document_identity_digest_and_excerpt_bounds_fail_closed(changes):
    s = snapshot()
    api = Documents(s)
    api.transform = lambda rows: [{**rows[0], **changes}]
    with pytest.raises(ValueError):
        run(read_document(api, s, source_id="manual", sha256=api.sha, limit=7))
