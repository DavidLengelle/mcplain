import httpx
from mcp.server.fastmcp import FastMCP


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.add_tool(make("a"))
    return mcp
