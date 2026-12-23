from threading import Thread

import httpx
from mcp.server.fastmcp import FastMCP


def make():
    def run(url: str) -> str:
        return httpx.get(url).text

    return run


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        action = make()
        Thread(target=action, args=(url,)).start()
        return "ok"

    return mcp
