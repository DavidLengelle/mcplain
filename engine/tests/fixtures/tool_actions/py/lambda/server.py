import httpx
from mcp.server.fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    mcp.add_tool(lambda url: httpx.get(url).text, name="read_page", description="Read a page")
    return mcp
