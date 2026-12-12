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


def rule(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector list is exactly ``selector``."""
    match = re.search(r"(?:^|\})\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", without_comments(css))
    assert match, f"no rule for {selector}"
    return match.group(1)


THEMES = {"dark": ":root", "light": '[data-theme="light"]'}  # a theme -> the selector of its rule in tokens.css


def theme(name: str) -> dict[str, str]:
    """Every token a theme's rule in tokens.css sets, by name, with its value."""
    return dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+?)\s*;", rule((CSS / "tokens.css").read_text(), THEMES[name])))


def colours(name: str) -> dict[str, str]:
    """A theme's tokens that are plain colours, as #rrggbb: one set to var(--other) takes that token's colour."""
    tokens = theme(name)
    found = {}
    for token, value in tokens.items():
        reference = re.fullmatch(r"var\((--[\w-]+)\)", value)
        colour = tokens.get(reference.group(1), "") if reference else value
        if re.fullmatch(r"#[0-9a-f]{6}", colour):
            found[token] = colour
    return found


def site_header(html: str) -> str:
    """What is inside a page's shared header (the name, the main nav, who is signed in)."""
    match = re.search(r'<header class="site-header">(.*?)</header>', html, re.S)
    assert match, "no site header"
    return match.group(1)
