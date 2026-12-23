import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    table = {"a": run}
    mcp.add_tool(table["a"], name="read_page", description="Read a page")
    return mcp
