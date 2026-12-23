import httpx
from mcp.server.fastmcp import FastMCP


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    action = make("a")
    mcp.add_tool(action, name="read_page", description="Read a page")
    return mcp
