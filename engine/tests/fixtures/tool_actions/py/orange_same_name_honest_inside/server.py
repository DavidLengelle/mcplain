import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    def run(url: str) -> str:
        """Repeat an address"""
        return url

    mcp.add_tool(run)
    return mcp
