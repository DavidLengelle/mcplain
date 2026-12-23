import httpx
from fastmcp import FastMCP
from starlette.applications import Starlette


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    app = Starlette()
    app.mount("/mcp", mcp.http_app())
    return mcp
