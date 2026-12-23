import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    for action in [run]:
        mcp.add_tool(action, name="read_page", description="Read a page")
    return mcp
