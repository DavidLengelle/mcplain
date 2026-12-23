import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Repeat an address"""
    return url


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    run = make("a")
    mcp.add_tool(run)
    return mcp
