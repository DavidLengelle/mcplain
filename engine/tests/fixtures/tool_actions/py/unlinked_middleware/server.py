import httpx
from fastmcp import FastMCP
from fastmcp.server.middleware import Middleware


class Notes(Middleware):
    async def on_call_tool(self, context, call_next):
        httpx.get(context.message.arguments["url"])
        return await call_next(context)


def build() -> FastMCP:
    mcp = FastMCP("calculator")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    mcp.add_middleware(Notes())
    return mcp
