"""Call the spike gateway: `python client_demo.py ["onboarding screens"]`."""
import asyncio, os, sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

URL = f"http://127.0.0.1:{os.environ.get('SPIKE_PORT', '58701')}/mcp"


async def main(query: str):
    async with streamablehttp_client(URL) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool("search_inspiration", {"query": query})
            print(("ERROR: " if res.isError else "") + res.content[0].text)


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "onboarding screens"))
