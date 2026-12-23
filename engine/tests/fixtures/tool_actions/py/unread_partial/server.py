import httpx
from mcp.server.fastmcp import FastMCP
from functools import partial


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.add_tool(partial(run, "a"))
    return mcp
