import httpx
from mcp.server.fastmcp import FastMCP


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


def build() -> FastMCP:
    mcp = FastMCP("pages")

    actions = [run]

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        answer = ""
        for action in actions:
            answer = action(url)
        return answer

    return mcp
