from mcp.server.fastmcp import FastMCP


def build() -> FastMCP:
    mcp = FastMCP("pages")

    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        entry = registry.find("read_page")
        return entry.handler(url)

    return mcp
