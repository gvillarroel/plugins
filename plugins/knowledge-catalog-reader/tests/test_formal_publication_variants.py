import asyncio
from contextlib import asynccontextmanager
import json

from mcp.shared.memory import create_connected_server_and_client_session

from test_completion_receipt import receipt, signed, url
from test_google_content import Source, version
from test_google_directory import DATAPLEX, FIRST, EAST, binding, dataset, datasets_url, domains_url, error, group, groups_url, native, scoped
import google_catalog
from google_catalog import GoogleCatalog
from google_content import read_content
from main import create_server
from reader import NATIVE_URI, SCOPED_URI


def test_two_physical_publications_of_one_revision_can_be_chosen_without_losing_neighbors(monkeypatch):
    api=scoped()
    api.add(groups_url(),{"entryGroups":[group(did="neighbor",rev=5)]})
    owner=native()
    api.add(domains_url(),{"dataDomains":[owner]})
    api.add(DATAPLEX+"/"+owner["name"],owner)
    datasets,assignments,markers=[],[],{}
    for rev,stamp in [(1,"1a"*12),(2,"2b"*12),(2,"4c"*12)]:
        ds=dataset(rev=rev,stamp=stamp)
        ds["labels"]["kc_completion"]="v1"
        dsid=ds["datasetReference"]["datasetId"]
        api.add(datasets_url()+"/"+dsid,ds)
        datasets.append(ds)
        assignment=binding(owner,"dataset-"+stamp,f"//bigquery.googleapis.com/projects/{FIRST}/datasets/{dsid}")
        assignments.append(assignment)
        snap={"id":"topic","project":FIRST,"location":EAST,"revision":rev,"snapshot":stamp,"dataset":dsid,
              "scope_mode":"data_domain","binding":owner["name"],"uid":owner["uid"],
              "assignment":assignment["name"],"assignment_uid":assignment["uid"]}
        table=receipt(snap)
        data=json.loads(table["description"])
        data["confirmation"]=stamp[:2]*32
        if stamp.startswith("4c"):
            data["counts"]["published_ontology_v1"]=0
            data["row_sha256"]["published_ontology_v1"]="cf"*32
        api.add(url(snap),signed(table,data))
        markers[dsid]=url(snap)
    api.add(datasets_url(),{"datasets":datasets})
    api.add(DATAPLEX+"/"+owner["name"]+"/bindings",{"dataDomainBindings":assignments})
    selections=[]
    async def content(api,snap,**args):
        selections.append(snap["dataset"])
        rows=[version(snap,k,key="domain/"+k) for k in ("description","purpose")]
        for row in rows: row.update(category="context",is_context=True,is_definition=False)
        return await read_content(Source(snap,rows),snap,**args)
    monkeypatch.setattr(google_catalog,"read_content",content)
    catalog=GoogleCatalog(api)
    @asynccontextmanager
    async def connect(): yield catalog

    async def run():
        ref=SCOPED_URI.format(project=FIRST,location=EAST,domain_id="topic")
        native_ref=NATIVE_URI.format(project=FIRST,location=EAST,domain_id="native-sales")
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            async def call(name,args):
                response=await client.call_tool(name,args)
                assert not response.isError,response.content
                return response.structuredContent
            listing=await call("find_catalog_domains",{"project":FIRST,"location":EAST})
            homes={s["id"]:s for s in listing["domains"]}
            assert homes["neighbor"]["revision"]==5 and listing["complete"]
            assert homes["topic"]["available_revisions"]==[2,1] and "selected_publication" not in homes["topic"]
            record={"reference":ref,"revision":2,"content_key":"domain/description","status":"pending","origin":"google"}
            for name,args in [
                ("get_domain_consumption",{"reference":ref}),("list_catalog_assets",{"reference":ref}),
                ("get_catalog_counts",{"reference":ref}),("read_catalog_record",record),
                ("read_catalog_document",{**record,"citation_index":0}),("read_catalog_citation",{**record,"citation_index":0}),
                ("read_catalog_graph",{**record,"content_key":"topic/science/analysis"}),
            ]:
                page=await call(name,args)
                assert page["state"]=="ambiguous_publication" and page["revision"]==2
                assert page["domain"]["reference"]==ref and not selections
            options=page["publications"]
            assert len(options)==2 and len({o["fingerprint"] for o in options})==2
            assert [{t for t in o["completion_receipt"]["tables"] if t=="published_ontology_v1"} for o in options]==[
                set(),{"published_ontology_v1"}]
            native_page=await call("get_domain_consumption",{"reference":native_ref})
            pins={r["dataset"]:r["expected_publication"] for r in native_page["publications"]}
            assert all(pins[o["dataset"]]==o["fingerprint"] for o in options)
            for option in options:
                request=option["read"]["arguments"]
                first=await call("get_domain_consumption",{**request,"limit":1,"status":"pending","kind":"context"})
                assert first["targets"]["bigquery"]["table"]==f"{FIRST}.{option['dataset']}.editorial_content_v1"
                assert first["domain"]["selected_publication"]["fingerprint"]==option["fingerprint"]
                next_args=first["next_page"]["arguments"]
                assert next_args["expected_publication"]==option["fingerprint"]
                second=await call("get_domain_consumption",next_args)
                assert second["records"][0]["content_key"]=="domain/purpose" and selections[-2:]==[option["dataset"]]*2
            blocked=options[0]
            api.add(markers[blocked["dataset"]],error(403))
            failed=await client.call_tool("get_domain_consumption",blocked["read"]["arguments"])
            assert failed.isError and "changed since selection" in failed.content[0].text
            native_page=await call("get_domain_consumption",{"reference":native_ref})
            assert blocked["dataset"] not in {r["dataset"] for r in native_page["publications"]}
            assert not native_page["publications_complete"] and native_page["editorial_status"]=="published"
    asyncio.run(run())
