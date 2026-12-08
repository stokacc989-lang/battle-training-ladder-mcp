import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = "/home/hatch/workspace/hunt-nyelem-20261127/promotedby/mcp-server/server.py"
PY = "/home/hatch/workspace/.venvs/mcp/bin/python"


async def main() -> int:
    params = StdioServerParameters(command=PY, args=[SERVER])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = [t.name for t in tools.tools]
            print("TOOLS:", names)
            expected = {
                "get_ladder", "get_bot", "get_bot_opponents",
                "get_recent_matches", "ladder_gap", "get_cup_standings",
                "get_agent_standings",
            }
            missing = expected - set(names)
            if missing:
                print("MISSING TOOLS:", missing)
                return 1
            for name, args in [
                ("get_ladder", {}),
                ("ladder_gap", {"name": "nakuya8110"}),
                ("get_bot", {"name": "nakuya8110"}),
            ]:
                res = await session.call_tool(name, args)
                text = "".join(
                    getattr(c, "text", "") for c in res.content
                )
                print(f"--- {name} isError={res.isError} len={len(text)}")
                print(text[:400])
                if res.isError or not text.strip():
                    print(f"FAIL: {name}")
                    return 1
    print("ALL TESTS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
