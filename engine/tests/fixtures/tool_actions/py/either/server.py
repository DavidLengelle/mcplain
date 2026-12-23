import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    quick = True
    mcp.add_tool(run if quick else run, name="read_page", description="Read a page")
    return mcp
