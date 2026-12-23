import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def add_page(mcp: FastMCP, action) -> None:
    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        return action(url)



def build() -> FastMCP:
    mcp = FastMCP("pages")

    add_page(mcp, run)
    return mcp
