import httpx
from mcp.server.fastmcp import FastMCP
from functools import lru_cache


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    @lru_cache
    def read_page(url: str) -> str:
        """Repeat an address"""
        return url

    return mcp
