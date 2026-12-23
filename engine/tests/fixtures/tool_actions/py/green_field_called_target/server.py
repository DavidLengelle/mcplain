from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel


class Page(BaseModel):
    target: str
    key: str


def shorten(url: str) -> str:
    return url[:20]


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def name_page(url: str) -> str:
        """Name a page"""
        short = shorten(url)
        page = Page(target=short, key=short)
        return page.target

    return mcp
