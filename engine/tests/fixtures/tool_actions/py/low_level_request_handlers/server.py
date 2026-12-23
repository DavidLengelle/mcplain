import httpx
from mcp.server.lowlevel import Server
from mcp.types import CallToolRequest, Tool


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


def build() -> Server:
    server = Server("pages")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [Tool(name="read_page", description="Read a page", inputSchema={"type": "object", "properties": {}})]

    server.request_handlers[CallToolRequest] = make("a")
    return server
