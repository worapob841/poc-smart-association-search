"""End-to-end MCP check: spawn the server over stdio and call tools via the MCP client SDK.

    .venv/bin/python scripts/mcp_client_check.py
"""

import asyncio

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    params = StdioServerParameters(command=".venv/bin/python", args=["-m", "smart_search.server"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("TOOLS:", [t.name for t in tools.tools])

            r = await session.call_tool("list_cameras", {})
            print("\nlist_cameras ->", r.content[0].text[:160], "...")

            r = await session.call_tool("search_detections", {
                "camera": "gunnolab-test", "gender": "male", "top_color": "ส้ม",
                "start_local": "2026-05-26 00:00", "end_local": "2026-05-27 00:00", "limit": 2})
            print("\nsearch_detections(male+orange) ->", r.content[0].text[:240], "...")

            r = await session.call_tool("run_sql", {"sql": "DELETE FROM video"})
            print("\nrun_sql(DELETE) ->", r.content[0].text[:160])

    print("\nMCP CLIENT CHECK OK")


asyncio.run(main())
