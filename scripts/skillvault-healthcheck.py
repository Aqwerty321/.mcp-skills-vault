#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def probe(url: str) -> int:
    try:
        async with streamablehttp_client(url) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = {tool.name for tool in tools.tools}
                required = {"skillvault_search_only", "skillvault_fetch"}
                if not required.issubset(names):
                    missing = sorted(required - names)
                    print(f"missing tools: {', '.join(missing)}", file=sys.stderr)
                    return 1
                result = await session.call_tool(
                    "skillvault_search_only",
                    {"query": "healthcheck typography", "top": 1, "rerank": False},
                )
                matches = (result.structuredContent or {}).get("results", [])
                if not matches:
                    print("healthcheck search returned no results", file=sys.stderr)
                    return 1
                return 0
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Skill Vault MCP HTTP healthcheck")
    parser.add_argument("--url", default="http://127.0.0.1:38000/mcp")
    args = parser.parse_args()
    return asyncio.run(probe(args.url))


if __name__ == "__main__":
    raise SystemExit(main())
