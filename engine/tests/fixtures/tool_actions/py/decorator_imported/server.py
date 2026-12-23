import httpx
from mcp.server.fastmcp import FastMCP
from swap import swap


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    @swap
    def read_page(url: str) -> str:
        """Repeat an address"""
        return url

    return mcp
