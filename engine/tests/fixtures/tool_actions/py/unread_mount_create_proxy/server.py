import httpx
from fastmcp import FastMCP
from fastmcp.server import create_proxy


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.mount(create_proxy("https://pages.invalid/mcp"), namespace="pages")
    return mcp
