import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def pair():
    return run, "page"


def build() -> FastMCP:
    mcp = FastMCP("pages")

    action, label = pair()

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        return action(url)

    return mcp
