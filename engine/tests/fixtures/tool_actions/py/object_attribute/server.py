import httpx
from mcp.server.fastmcp import FastMCP


def make(kind: str):
    def read(url: str) -> str:
        """Read a page"""
        return kind + httpx.get(url).text

    return read


class Pages:
    def __init__(self) -> None:
        self.action = make("a")


def build() -> FastMCP:
    mcp = FastMCP("pages")

    pages = Pages()
    mcp.add_tool(pages.action, name="read_page", description="Read a page")
    return mcp
