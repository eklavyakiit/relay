from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

server = FastMCP("Relay local demo")


class WordCount(BaseModel):
    words: int


class Uppercase(BaseModel):
    text: str


@server.tool()
def word_count(text: str) -> WordCount:
    """Count whitespace-separated words locally."""
    return WordCount(words=len(text.split()))


@server.tool()
def uppercase(text: str) -> Uppercase:
    """Convert local text to uppercase."""
    return Uppercase(text=text.upper())


if __name__ == "__main__":
    server.run()
