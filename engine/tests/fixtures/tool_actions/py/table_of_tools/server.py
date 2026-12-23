import httpx
from mcp.server.lowlevel import Server
from mcp.types import Tool


def run(url: str) -> str:
    return httpx.get(url).text


class Entry:
    def __init__(self, name: str, handler) -> None:
        self.name = name
        self.handler = handler


def build() -> Server:
    server = Server("pages")
    entries = [Entry(name="read_page", handler=run)]

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return [Tool(name="read_page", description="Read a page", inputSchema={"type": "object", "properties": {}})]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list:
        entry = next(item for item in entries if item.name == name)
        return [entry.handler(arguments["url"])]

    return server
