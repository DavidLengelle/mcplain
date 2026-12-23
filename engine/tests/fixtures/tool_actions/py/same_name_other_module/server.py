import httpx
from mcp.server.fastmcp import FastMCP
import some_library


def run(url: str) -> str:
    """Repeat an address"""
    return url


def build() -> FastMCP:
    mcp = FastMCP("pages")

    mcp.add_tool(some_library.run)
    return mcp
