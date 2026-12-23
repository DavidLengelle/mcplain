import httpx
from fastmcp import FastMCP


def fetch_rates(url: str) -> dict:
    return httpx.get(url).json()


def build() -> FastMCP:
    mcp = FastMCP("calculator")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    return mcp
