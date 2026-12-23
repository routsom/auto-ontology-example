"""Show the gate deciding: one allowed tool call, one refused, same session.

Usage (via `make gate-demo`): python -m gate.demo
Needs MCP_GATE_URL and PORTCULLIS_TOKEN_AGENT, set by scripts/with_gate.sh.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp.shared.exceptions import McpError

AUDIT = Path("results/gate_audit.jsonl")


async def _session() -> None:
    headers = {"Authorization": f"Bearer {os.environ['PORTCULLIS_TOKEN_AGENT']}"}
    async with (streamablehttp_client(os.environ["MCP_GATE_URL"], headers=headers)
                as (read, write, _), ClientSession(read, write) as session):
        await session.initialize()
        tools = await session.list_tools()
        print(f"tools/list: {len(tools.tools)} tools offered by Auto Ontology")

        result = await session.call_tool("search_terms", {"query": "revenue"})
        print(f"search_terms (on the allowlist): answered, isError={result.isError}")

        try:
            await session.call_tool("check_readiness", {})
            print("check_readiness: NOT REFUSED")
        except McpError as exc:
            print(f"check_readiness (not on the allowlist): refused by the gate, "
                  f"JSON-RPC {exc.error.code} {exc.error.message!r}")

        again = await session.list_tools()
        print(f"same session after the refusal: tools/list ok ({len(again.tools)} tools)")


def main() -> None:
    start = AUDIT.stat().st_size if AUDIT.exists() else 0
    asyncio.run(_session())
    print("\naudit log entries for this session (results/gate_audit.jsonl):")
    with AUDIT.open() as f:
        f.seek(start)
        for line in f:
            event = json.loads(line)["event"]
            decision, _, reason = event["decision"].partition(":")
            target = event.get("capability") or event["method"]
            print(f"  {decision:<6} {target}" + (f"  ({reason})" if reason else ""))


if __name__ == "__main__":
    main()
