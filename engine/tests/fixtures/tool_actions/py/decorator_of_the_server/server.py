import httpx
from mcp.server.fastmcp import FastMCP


def swap(action):
    def read(url: str) -> str:
        """Read a page"""
        return httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    @swap
    def read_page(url: str) -> str:
        """Repeat an address"""
        return url

    return mcp
