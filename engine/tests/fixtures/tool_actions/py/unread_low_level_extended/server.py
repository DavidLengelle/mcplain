import httpx
from mcp.server.lowlevel import Server
from mcp.types import CallToolRequest, Tool
from some_library import list_more


def build() -> Server:
    server = Server("pages")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        tools = [Tool(name="add", description="Read a page", inputSchema={"type": "object", "properties": {}})]
        tools.extend(list_more())
        return tools

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        return [arguments]

    return server
