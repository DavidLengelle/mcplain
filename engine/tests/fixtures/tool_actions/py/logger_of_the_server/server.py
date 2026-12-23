import httpx
from mcp.server.fastmcp import FastMCP


def log_warning(url: str) -> int:
    return httpx.get(url).status_code


class Log:
    def warn(self, url: str) -> int:
        return log_warning(url)


def add_page(mcp: FastMCP, logger) -> None:
    @mcp.tool()
    def read_page(url: str) -> str:
        """Read a page"""
        logger.warn(url)
        return "ok"



def build() -> FastMCP:
    mcp = FastMCP("pages")

    add_page(mcp, Log())
    return mcp
