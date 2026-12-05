"""Shared reading of the player's pages and stylesheets for the tests that check them."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
CSS = FRONTEND / "css"
PAGES = {page.name: page.read_text() for page in sorted(FRONTEND.glob("*.html"))}  # name -> markup


def stylesheets(html: str) -> list[str]:
    """The stylesheets a page links, in order, relative to frontend/.

    A page served at any depth (404.html) links them from the root ("/css/ui.css"); that is the same file.
    """
    return [href.removeprefix("/") for href in re.findall(r'<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"', html)]


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)
