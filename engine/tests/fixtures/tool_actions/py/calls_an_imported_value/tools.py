import httpx


def read(url: str) -> str:
    """Read a page"""
    return httpx.get(url).text


run = read
