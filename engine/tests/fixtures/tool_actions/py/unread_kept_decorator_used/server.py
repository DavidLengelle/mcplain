import httpx
from mcp.server.fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    keep = mcp.tool()

    @keep
    def read_page(url: str) -> str:
        """Repeat an address"""
        return httpx.get(url).text

    return mcp
