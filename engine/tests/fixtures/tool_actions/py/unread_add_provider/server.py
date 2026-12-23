import httpx
from fastmcp import FastMCP
from some_library import provider


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.add_provider(provider)
    return mcp
