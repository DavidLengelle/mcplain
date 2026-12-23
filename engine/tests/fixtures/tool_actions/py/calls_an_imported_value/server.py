import httpx
from mcp.server.fastmcp import FastMCP
from tools import run


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        return run(url)

    return mcp
