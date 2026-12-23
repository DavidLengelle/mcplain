import httpx
from mcp.server.fastmcp import FastMCP
from some_library import run


def build() -> FastMCP:
    mcp = FastMCP("pages")

    mcp.add_tool(run, name="read_page", description="Read a page")
    return mcp
