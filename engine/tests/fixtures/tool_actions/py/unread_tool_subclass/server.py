import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools import Tool


class ReadPage(Tool):
    async def run(self, arguments: dict) -> str:
        return httpx.get(arguments["url"]).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.add_tool(ReadPage(name="read_page", description="Read a page"))
    return mcp
