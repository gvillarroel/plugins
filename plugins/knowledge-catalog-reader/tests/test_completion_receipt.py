import asyncio
import base64
from copy import deepcopy
import hashlib
import json

import pytest

from test_google_directory import API, BIGQUERY, DATAPLEX, EAST, FIRST, NUMBER, STAMP, binding, dataset, datasets_url
from test_google_directory import domains_url, error, group, groups_url, native, scoped
from google_directory import CRM
from test_google_content import run, snapshot
from test_snapshot_reference import ExactReads
from google_catalog import GoogleCatalog
from google_completion import CompletionError, FIELDS, REQUIRED_TABLES, TABLE, V1, verified_completion
from reader import consumption, find_domains


def signed(table, manifest):
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    table["description"] = raw
    table["labels"]["kc_manifest"] = base64.b32encode(hashlib.sha256(raw.encode()).digest()).decode().lower().rstrip("=")
    return table


def receipt(s):
    resource = f"//bigquery.googleapis.com/projects/{s['project']}/datasets/{s['dataset']}"
    manifest = {k:s[k] for k in ("revision","project","location","snapshot","dataset","scope_mode")}
    manifest.update(domain_id=s["id"], protocol=V1, resource=resource, ledger=resource+"/tables/editorial_content_v1",
                    dataset_created="1740000000000", confirmation="ea"*32, counts={t:0 for t in REQUIRED_TABLES},
                    row_sha256={t:"19"*32 for t in REQUIRED_TABLES})
    keys = ("entry_group", "entry_group_uid") if s["scope_mode"] == "entry_group" else ("binding","uid","assignment","assignment_uid")
    manifest.update({k:s[k] for k in keys})
    if s.get("entry_group"):
        manifest["native_entries"] = {k:s[k] for k in ("entry_group","entry_group_uid")}
    table = {"tableReference":{"projectId":s["project"],"datasetId":s["dataset"],"tableId":TABLE},
             "type":"TABLE","numRows":"0","labels":{"kc_completion":"v1","kc_domain":s["id"],"kc_snapshot":s["snapshot"]},
             "schema":{"fields":[{"name":"publication","type":"STRING","mode":"NULLABLE"}]}}
    return signed(table,manifest)


def url(s):
    return f"{BIGQUERY}/projects/{s['project']}/datasets/{s['dataset']}/tables/{TABLE}"


@pytest.mark.parametrize("visible_tag", ["group","dataset","both"])
@pytest.mark.parametrize("outcome", ["complete","missing","denied","bad-signature","new-protocol"])
def test_latest_only_accepts_a_committed_new_revision_and_isolates_an_unreadable_marker(visible_tag,outcome):
    api = scoped()
    stamp = "cd"*12
    current = group(rev=9, stamp=stamp)
    new = dataset(rev=9, stamp=stamp)
    tag = "v2" if outcome == "new-protocol" else "v1"
    if visible_tag in ("group","both"):
        current["labels"]["kc_completion"] = tag
    if visible_tag in ("dataset","both"):
        new["labels"]["kc_completion"] = tag
    api.add(groups_url(), {"entryGroups":[group(rev=7),current,group(did="other",rev=14)]})
    api.add(datasets_url(), {"datasets":[dataset(rev=7),new]})
    s = {"scope_mode":"entry_group","id":"topic","revision":9,"snapshot":stamp,"project":FIRST,"location":EAST,
         "dataset":new["datasetReference"]["datasetId"],"entry_group":current["name"],"entry_group_uid":current["uid"]}
    marker = receipt(s)
    if outcome == "bad-signature":
        marker["labels"]["kc_manifest"] = "a"*52
    elif outcome in ("missing","denied"):
        marker = error(404,"notFound") if outcome == "missing" else error(403)
    api.add(url(s), marker)
    result = run(find_domains(GoogleCatalog(api), project=FIRST, location=EAST))
    domains = {row["id"]:row for row in result["domains"]}
    topic, other = domains["topic"], domains["other"]
    assert other["revision"] == 14 and other["revision_discovery"] == "complete"
    assert other["completion"] == {"state":"legacy_unmarked"}
    marker_calls = [p for u,p in api.calls if u.endswith("/"+TABLE)]
    if outcome == "complete":
        assert topic["available_revisions"] == [9,7] and topic["revision_discovery"] == "complete"
        assert topic["completion"]["state"] == "receipt_verified"
        assert topic["completion"]["sha256"] == hashlib.sha256(marker["description"].encode()).hexdigest()
        assert result["complete"]
    else:
        assert topic["available_revisions"] == [7] and topic["revision_discovery"] == "partial"
        assert topic["completion"]["state"] == "legacy_unmarked" and not result["complete"]
        issue, = topic["revision_diagnostics"]
        assert (issue["domain_id"],issue["revision"],issue["table"]) == ("topic",9,TABLE)
        if outcome in ("missing","denied"):
            assert (issue["status"],issue["publication_state"]) == ((404,"incomplete") if outcome=="missing" else (403,"unverified"))
        with pytest.raises(ValueError,match="Could not verify revision 9"):
            run(consumption(GoogleCatalog(api),topic["reference"],revision=9))
    assert marker_calls == ([] if outcome == "new-protocol" else [{"fields":FIELDS}])


@pytest.mark.parametrize("outcome", ["complete","missing","denied"])
def test_native_domain_exposes_its_exact_bindings_without_claiming_incomplete_publications(outcome):
    api = scoped()
    formal=native()
    parent=DATAPLEX+"/"+formal["name"]
    assigned=binding(formal)
    new=dataset()
    new["labels"]["kc_completion"]="v1"
    ds=new["datasetReference"]["datasetId"]
    api.add(parent,formal)
    api.add(parent+"/bindings",{"dataDomainBindings":[assigned]})
    api.add(datasets_url()+"/"+ds,new)
    s={"id":"topic","project":FIRST,"location":EAST,"revision":2,"snapshot":STAMP,"dataset":ds,
       "scope_mode":"data_domain","binding":formal["name"],"uid":formal["uid"],"assignment":assigned["name"],
       "assignment_uid":assigned["uid"]}
    marker=receipt(s) if outcome=="complete" else error(404 if outcome=="missing" else 403)
    api.add(url(s),marker)
    ref=f"kc-domain://projects/{FIRST}/locations/{EAST}/dataDomains/native-sales"
    page=run(consumption(GoogleCatalog(api),ref))
    assert page["bindings"]==[assigned] and page["bindings_complete"]
    assert page["editorial_status"]==("published" if outcome=="complete" else "unknown")
    assert page["publications_complete"]==(outcome=="complete")
    assert bool(page.get("publications"))==(outcome=="complete")


@pytest.mark.parametrize("where",["group","dataset"])
def test_physical_reference_requires_its_marker_even_with_a_valid_anchor(where):
    s=snapshot(rev=9)
    class Pinned(ExactReads):
        async def get(self, location, *, params=None):
            if location==url(s):
                assert params=={"fields":FIELDS}
                if isinstance(self.marker,Exception):
                    raise self.marker
                return self.marker
            return await super().get(location,params=params)
    api=Pinned(s)
    (api.labels if where=="group" else api.dataset["labels"])["kc_completion"]="v1"
    api.dataset["creationTime"]="1740000000000"
    api.marker=error(403)
    with pytest.raises(type(api.marker)):
        run(consumption(GoogleCatalog(api),api.reference))
    assert not api.queries
    api.marker=receipt(s)
    result=run(find_domains(GoogleCatalog(api),api.reference))
    assert result["domains"][0]["completion"]["state"]=="receipt_verified" and not api.queries
    api.dataset["creationTime"]="1740000000999"
    with pytest.raises(CompletionError,match="COMPLETION_SCOPE_MISMATCH"):
        run(find_domains(GoogleCatalog(api),api.reference))


@pytest.mark.parametrize("numeric_listing,denied", [(True,False),(False,False),(True,True),(False,True)])
def test_project_number_in_the_publisher_index_can_be_proven_by_the_exact_native_get(numeric_listing,denied):
    api=scoped()
    api.add(f"{CRM}/{FIRST}",error())
    native_group=group(rev=9)
    numeric_name=native_group["name"].replace(FIRST,NUMBER)
    s={"scope_mode":"entry_group","id":"topic","revision":9,"snapshot":STAMP,"project":FIRST,"location":EAST,
       "dataset":dataset(rev=9)["datasetReference"]["datasetId"],"entry_group":native_group["name"],
       "entry_group_uid":native_group["uid"]}
    marker=receipt(s)
    data=json.loads(marker["description"])
    data["native_entries"]["entry_group"]=numeric_name
    api.add(url(s),signed(marker,data))
    native_group["labels"]["kc_completion"]="v1"
    api.add(groups_url(),{"entryGroups":[{**native_group,"name":numeric_name if numeric_listing else s["entry_group"]}]})
    exact=DATAPLEX+"/"+s["entry_group"]
    from google_api import GoogleAPIError
    api.add(exact,GoogleAPIError("dataplex.googleapis.com",403,"PERMISSION_DENIED","No access.") if denied
            else {"name":numeric_name,"uid":s["entry_group_uid"]})
    result=run(find_domains(GoogleCatalog(api),project=FIRST,location=EAST))
    assert not result["complete"]  # Resource Manager denied project discovery independently.
    assert sum(u==exact for u,_ in api.calls)==1
    if denied:
        assert result["domains"]==[]
        assert any(i["operation"]=="entryGroups.get" and i["status"]==403 for i in result["diagnostics"])
    else:
        row,=result["domains"]
        assert row["project"]==FIRST and row["project_number"]==NUMBER
        assert row["completion"]["state"]=="receipt_verified" and row["revision_discovery"]=="complete"
    assert not any("/projects/"+NUMBER+"/" in u for u,_ in api.calls)


@pytest.mark.parametrize("mutation", ["owner","dataset","scope","uid","linked_index","revision","stamp","missing_table",
    "digest","row_count","negative","confirmation","resource","ledger","schema","populated","label","table_id"])
def test_wrong_publication_or_invalid_receipt_cannot_verify_even_with_a_matching_manifest_checksum(mutation):
    s={**snapshot(),"completion_protocol":"v1"}
    table=receipt(s)
    doc=json.loads(table["description"])
    if mutation in ("scope","uid","revision","stamp","confirmation","resource","ledger","owner","dataset"):
        key={"scope":"scope_mode","uid":"entry_group_uid","stamp":"snapshot","owner":"project"}.get(mutation,mutation)
        doc[key]=8 if mutation=="revision" else "wrong"
    elif mutation=="linked_index":
        doc["native_entries"]["entry_group_uid"]="another"
    elif mutation=="missing_table":
        del doc["counts"]["items"],doc["row_sha256"]["items"]
    elif mutation=="digest":
        doc["row_sha256"]["items"]="..."
    elif mutation in ("row_count","negative"):
        doc["counts"]["items"]=True if mutation=="row_count" else -1
    elif mutation=="schema":
        table["schema"]["fields"][0]["name"]="records"
    elif mutation=="populated":
        table["numRows"]="1"
    elif mutation=="label":
        table["labels"]["kc_domain"]="other"
    elif mutation=="table_id":
        table["tableReference"]["tableId"]="other"
    api=API()
    api.add(url(s),signed(table,doc))
    with pytest.raises(CompletionError):
        run(verified_completion(api,s))


def test_a_formal_receipt_without_an_index_cannot_adopt_an_unrelated_group_for_its_data_reads():
    s={**snapshot(formal=True),"completion_protocol":"v1"}
    marker=receipt(s)
    manifest=json.loads(marker["description"])
    del manifest["native_entries"]
    api=API()
    api.add(url(s),signed(marker,manifest))
    accepted=run(verified_completion(api,s))
    assert accepted["binding"]==s["binding"] and "entry_group" not in accepted and "entry_group_uid" not in accepted
