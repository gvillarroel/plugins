import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
import sys
from unittest.mock import AsyncMock

import httpx
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from google_api import GoogleAPIClient, GoogleAPIError, with_current_gcloud
from main import create_server


URL = "https://dataplex.googleapis.com/v1/projects/reader-sample/locations/us-east1/entryGroups"


def test_new_tool_mention_and_resource_recheck_the_current_operator_after_logout():
    active = "first"
    credential_calls = []
    async def cli(*args):
        assert args == ("auth", "print-access-token")
        credential_calls.append(active)
        if active is None:
            raise GoogleAPIError("gcloud", None, "CLI_AUTHENTICATION", "No active login.")
        return active
    def handle(request):
        return httpx.Response(200, json={"domain":request.headers["Authorization"].split()[1]})
    async def run():
        nonlocal active
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=cli)
            @asynccontextmanager
            async def connect():
                async def directory(name, args):
                    assert name == "list_domains"
                    pages = await asyncio.gather(*(api.get(URL) for _ in range(4)))
                    assert all(page == pages[0] for page in pages)
                    did = pages[0]["domain"]
                    return {"domains":[{"id":did,"title":did,"project":None,"location":None,"revision":1}]}
                yield directory
            async with create_connected_server_and_client_session(create_server(connector=connect)) as client:
                a = await client.call_tool("find_catalog_domains", {})
                assert [r["id"] for r in a.structuredContent["domains"]] == ["first"]
                active = "second"
                b = await client.call_tool("mention_catalog_domains", {"query":""})
                assert [r["name"] for r in b.structuredContent["items"]] == ["second"]
                active = None
                with pytest.raises(Exception, match="No active login"):
                    await client.read_resource("kc-domain://catalog/second")
                blocked = await client.call_tool("find_catalog_domains", {})
                assert blocked.isError and "CLI_AUTHENTICATION" in blocked.content[0].text
                active = "restored"
                c = await client.read_resource("kc-domain://catalog/restored")
                assert '"restored"' in c.contents[0].text
        assert credential_calls == ["first", "second", None, None, "restored"]
    asyncio.run(run())


def test_an_expired_token_restarts_all_pages_under_one_identity():
    requests = []
    cli = AsyncMock(side_effect=["first", "second"])
    def handle(request):
        token = request.headers["Authorization"].split()[1]
        page = request.url.params["page"]
        requests.append((token,page))
        if (token,page) == ("first","2"):
            return httpx.Response(401, json={"error":{"status":"UNAUTHENTICATED","message":"Expired."}})
        return httpx.Response(200, json={"visible_to":token})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            api = GoogleAPIClient(http, cli=cli)
            async def pages():
                return [(await api.get(URL,params={"page":p}))["visible_to"] for p in (1,2)]
            assert await with_current_gcloud(pages) == ["second","second"]
        assert requests == [("first","1"),("first","2"),("second","1"),("second","2")]
    asyncio.run(run())


@pytest.mark.parametrize("credentials,requests_expected", [
    (["rejected","rejected"], ["rejected"]), (["expired","still-denied"], ["expired","still-denied"]),
])
def test_denied_call_keeps_google_error_and_stops_after_one_renewal(credentials, requests_expected):
    sent = []
    def deny(request):
        sent.append(request.headers["Authorization"].split()[1])
        return httpx.Response(401, json={"error":{"status":"UNAUTHENTICATED","message":"Please sign in."}})
    async def run():
        cli = AsyncMock(side_effect=credentials)
        async with httpx.AsyncClient(transport=httpx.MockTransport(deny)) as http:
            api = GoogleAPIClient(http, cli=cli)
            with pytest.raises(GoogleAPIError) as err:
                await with_current_gcloud(api.get,URL)
            assert (err.value.status,err.value.reason)==(401,"UNAUTHENTICATED")
        assert sent==requests_expected and cli.await_count==2
    asyncio.run(run())


def test_overlapping_reads_keep_separate_authentication_and_cancellation():
    owner = ContextVar("operator")
    observed = []
    both = asyncio.Event()
    gate = asyncio.Event()
    async def cli(*args):
        account = owner.get()
        observed.append(account)
        if len(observed) == 2:
            both.set()
        await gate.wait()
        return account
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
                httpx.Response(200, json={"identity":request.headers["Authorization"]}))) as http:
            api = GoogleAPIClient(http, cli=cli)
            async def read_as(operator):
                reset = owner.set(operator)
                try: return await with_current_gcloud(api.get,URL)
                finally: owner.reset(reset)
            first, second = [asyncio.create_task(read_as(name)) for name in ("first","second")]
            await both.wait()
            first.cancel()
            gate.set()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert await second == {"identity":"Bearer second"}
            assert await read_as("third") == {"identity":"Bearer third"}
        assert sorted(observed)==["first","second","third"]
    asyncio.run(run())
