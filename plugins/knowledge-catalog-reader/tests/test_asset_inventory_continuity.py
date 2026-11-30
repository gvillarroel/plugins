import asyncio
from contextlib import asynccontextmanager

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from test_google_assets import Tables, row
from test_google_content import snapshot
import google_catalog
from google_catalog import GoogleCatalog
from main import create_server
from reader import SCOPED_URI


@pytest.mark.parametrize("change", ["insert", "remove", "recreate", "expiration", "type"])
def test_mcp_asset_continuations_detect_changes_and_restart_in_the_same_publication(monkeypatch, change):
    s={**snapshot(),"title":"Science"}
    reference=SCOPED_URI.format(**s,domain_id=s["id"])
    rows=[row(s, t, creationTime="1700000000000") for t in ("b","d","f")]
    api=Tables(s,{"tables":rows})
    async def discover(api,**scope):
        return {"snapshots":[s]}
    monkeypatch.setattr(google_catalog,"discover",discover)
    @asynccontextmanager
    async def connect():
        yield GoogleCatalog(api)

    async def run():
        async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
            async def read(args):
                result=await client.call_tool("list_catalog_assets",args)
                assert not result.isError,result.content
                return result.structuredContent
            bad=await client.call_tool("list_catalog_assets",{"reference":reference,"expected_inventory":"stale"})
            assert bad.isError and not api.calls
            initial=await read({"reference":reference,"limit":1})
            args=initial["next_page"]["arguments"]
            assert args["expected_inventory"]==initial["inventory_fingerprint"] and args["expected_publication"]
            assert [r["table_id"] for r in initial["assets"]]==["b"]
            rows.reverse()
            unchanged=await read(args)
            assert [r["table_id"] for r in unchanged["assets"]]==["d"]
            assert unchanged["inventory_fingerprint"]==initial["inventory_fingerprint"]
            if change=="insert":
                rows.append(row(s,"a"))
            elif change=="remove":
                rows.pop()
            elif change=="recreate":
                rows[-1]["creationTime"]="1700000000999"
            elif change=="expiration":
                rows[-1]["expirationTime"]="1700000000999"
            else:
                rows[-1]["type"]="VIEW"
            changed=await read(args)
            assert changed["state"]=="asset_inventory_changed" and not {"assets","next_page","next_offset"} & changed.keys()
            assert changed["inventory_fingerprint"]!=initial["inventory_fingerprint"] and changed["expected_inventory"]==args["expected_inventory"]
            restart=changed["restart_page"]["arguments"]
            assert restart=={k:v for k,v in {**args,"offset":0}.items() if k!="expected_inventory"}
            fresh=await read(restart)
            assert fresh["state"]=="catalog_assets" and fresh["offset"]==0
            assert fresh["domain"]==initial["domain"] and fresh["inventory_fingerprint"]==changed["inventory_fingerprint"]
            assert len(api.calls)==8  # The existing datasets.get and tables.list per read, no new lookups or SQL jobs.
    asyncio.run(run())
