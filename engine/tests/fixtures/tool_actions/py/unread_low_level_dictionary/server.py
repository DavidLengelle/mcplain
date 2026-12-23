import httpx
from mcp.server.lowlevel import Server
from mcp.types import CallToolRequest, Tool


def describe() -> dict:
    return {"name": "read_page"}


def build() -> Server:
    server = Server("pages")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [Tool(name="add", description="Read a page", inputSchema={"type": "object", "properties": {}}), Tool(**describe())]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        return [arguments]

    return server
