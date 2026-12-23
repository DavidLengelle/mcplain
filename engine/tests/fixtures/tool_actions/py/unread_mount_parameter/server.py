import httpx
from fastmcp import FastMCP
from some_library import other


def attach(mcp: FastMCP, extra) -> None:
    mcp.mount(extra)


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    attach(mcp, other)
    return mcp
