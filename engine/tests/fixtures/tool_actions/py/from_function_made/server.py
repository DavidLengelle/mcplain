import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.tools import Tool


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    mcp.add_tool(Tool.from_function(make("a"), name="read_page", description="Read a page"))
    return mcp
