import httpx
from fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.mount(FastMCP.as_proxy("https://pages.invalid/mcp"))
    return mcp
