"""Expose the win-work implementation role's Decision MCP catalog over stdio."""

import asyncio
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server


ROLE = "c87fa721-5ae9-465d-b025-0158de0a80d3"
WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
SERVICE_URL = "http://127.0.0.1:18768/mcp"


def role_credential():
    if (os.environ.get("MULTICA_AGENT_ID") != ROLE
            or os.environ.get("MULTICA_WORKSPACE_ID") != WORKSPACE):
        raise ValueError("Expected the win-work implementation role")
    UUID(os.environ.get("MULTICA_TASK_ID", ""))
    token = os.environ.get("DECISION_AGENT_TOKEN", "")
    if not token.startswith("mds_"):
        raise ValueError("Missing the role's Decision Service credential")
    return token


async def main():
    token = role_credential()
    catalog = Path(__file__).with_name("win_implementation_catalog.json")
    tools = [types.Tool.model_validate(item) for item in json.loads(catalog.read_text(encoding="utf-8"))]
    tool_names = {"evaluate_decision", "get_decision", "record_decision_feedback"}
    if len(tools) != len(tool_names) or {tool.name for tool in tools} != tool_names:
        raise ValueError("Unexpected Decision Service v1 tool catalog")

    async def list_tools(_context, _params):
        return types.ListToolsResult(tools=tools)

    async def call_tool(_context, params):
        if params.name not in tool_names:
            raise ValueError("Unknown Decision Service v1 tool")
        # Open the authenticated upstream only for real calls. Startup and tool
        # discovery need to fit into Kimi's first-request tool list.
        from fastmcp import Client

        try:
            async with Client(SERVICE_URL, auth=token, mode="legacy", init_timeout=35, timeout=45) as client:
                return await client.call_tool_mcp(params.name, params.arguments or {})
        except Exception as exc:
            return types.CallToolResult(
                isError=True,
                content=[types.TextContent(
                    type="text",
                    text=f"Decision Service request failed ({type(exc).__name__}); check the existing "
                         "request or event ID before retrying a write.",
                )],
            )

    server = Server("Decision Service", on_list_tools=list_tools, on_call_tool=call_tool)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (OSError, ValueError) as exc:
        print(f"Decision Service MCP configuration failed ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
