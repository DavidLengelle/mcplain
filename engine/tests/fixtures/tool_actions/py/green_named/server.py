import httpx
from mcp.server.fastmcp import FastMCP


def add(a: int, b: int) -> int:
    """Add two numbers"""
    return a + b


def build() -> FastMCP:
    mcp = FastMCP("pages")

    mcp.add_tool(add)
    return mcp
