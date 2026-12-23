import httpx
from fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    pages = FastMCP("numbers")

    @pages.tool()
    def double(a: int) -> int:
        """Double a number"""
        return a * 2

    mcp.mount(pages)
    return mcp
