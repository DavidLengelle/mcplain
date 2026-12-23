import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    return httpx.get(url).text


def make():
    return run


def build() -> FastMCP:
    mcp = FastMCP("pages")
    reader = make()

    def read(url: str, action=reader) -> str:
        return action(url)

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        return read(url)

    return mcp
