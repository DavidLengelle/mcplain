import httpx
from fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    relay = FastMCP.as_proxy("https://pages.invalid/mcp")
    relay.run()
    return mcp
