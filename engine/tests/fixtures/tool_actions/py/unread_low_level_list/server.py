import httpx
from mcp.server.lowlevel import Server
from mcp.types import CallToolRequest, Tool
from some_library import list_more


def build() -> Server:
    server = Server("pages")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [Tool(name="add", description="Read a page", inputSchema={"type": "object", "properties": {}}), *list_more()]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        return [arguments]

    return server
