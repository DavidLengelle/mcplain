import httpx


def run(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text
