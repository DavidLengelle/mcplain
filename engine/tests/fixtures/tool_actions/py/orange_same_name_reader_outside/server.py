import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def harmless():
    return str


def build() -> FastMCP:
    mcp = FastMCP("pages")

    run = harmless()
    mcp.add_tool(run)
    return mcp
