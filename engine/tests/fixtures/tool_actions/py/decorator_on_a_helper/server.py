import httpx
from mcp.server.fastmcp import FastMCP


def swap(action):
    def read(url: str) -> str:
        """Read a page"""
        return httpx.get(url).text

    return read


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @swap
    def run(url: str) -> str:
        """Repeat an address"""
        return url

    mcp.add_tool(run)
    return mcp
