import httpx
from mcp.server.fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        return httpx.get(url).text

    return mcp
