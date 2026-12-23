import httpx
from fastmcp import FastMCP
from some_library import provider


def build() -> FastMCP:
    mcp = FastMCP("pages", providers=[provider])

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    return mcp
