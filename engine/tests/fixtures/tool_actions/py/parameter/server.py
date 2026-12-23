import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def add_page(mcp: FastMCP, action) -> None:
    mcp.add_tool(action, name="read_page", description="Read a page")


def build() -> FastMCP:
    mcp = FastMCP("pages")

    add_page(mcp, run)
    return mcp
