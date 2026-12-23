import httpx
from mcp.server.lowlevel import Server
from mcp.types import CallToolRequest, Tool


def build() -> Server:
    server = Server("pages")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [Tool(name="read_page", description="Read a page", inputSchema={"type": "object", "properties": {}})]

    return server
