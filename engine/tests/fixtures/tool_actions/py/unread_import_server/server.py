import httpx
from fastmcp import FastMCP
from some_library import other


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.import_server("pages", other)
    return mcp
