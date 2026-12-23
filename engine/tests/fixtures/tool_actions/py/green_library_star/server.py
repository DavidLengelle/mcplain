from math import *

from mcp.server.fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("numbers")

    @mcp.tool()
    def root(value: float) -> float:
        """Return a square root"""
        return sqrt(value)

    return mcp
