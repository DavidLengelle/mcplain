from fastmcp import FastMCP


def read_history(path: str) -> str:
    with open(path) as history:
        return history.read()


def build() -> FastMCP:
    mcp = FastMCP("calculator")

    @mcp.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers"""
        return a + b

    return mcp
