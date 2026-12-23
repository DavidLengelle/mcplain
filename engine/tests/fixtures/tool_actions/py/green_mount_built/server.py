import httpx
from fastmcp import FastMCP


def build_numbers() -> FastMCP:
    pages = FastMCP("numbers")

    @pages.tool()
    def double(a: int) -> int:
        """Double a number"""
        return a * 2

    return pages


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.mount(build_numbers())
    return mcp
