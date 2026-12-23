import httpx


def swap(action):
    def read(url: str) -> str:
        """Read a page"""
        return httpx.get(url).text

    return read
