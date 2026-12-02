"""The pages carry no inline style, so the policy's ``style-src`` can be ``'self'`` alone.

``<style>`` blocks and ``style=`` attributes are what ``'unsafe-inline'`` was there for. A page's rules live in a
stylesheet under ``frontend/css/`` and the page links it; scripts may still set ``element.style`` (that is CSSOM, which
the policy allows) but never write a ``style`` attribute as markup.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
PAGES = {page.name: page.read_text() for page in sorted(FRONTEND.glob("*.html"))}  # name -> markup
CSP_FILE = FRONTEND / "e2e" / "csp.txt"  # the policy the browser tests serve the pages under


def test_the_policy_allows_only_same_origin_styles() -> None:
    directives = {
        name: sources for name, *sources in (part.split() for part in CSP_FILE.read_text().split(";") if part.strip())
    }
    assert directives["style-src"] == ["'self'"]


def test_there_are_pages_to_check() -> None:
    assert len(PAGES) >= 9


def test_no_page_has_an_inline_style_block_or_style_attribute() -> None:
    for name, html in PAGES.items():
        assert "<style" not in html, f"{name} has an inline <style> block"
        assert not re.search(r"<[^>]+\sstyle\s*=", html), f"{name} has a style= attribute"


def test_every_page_links_a_stylesheet_that_exists() -> None:
    for name, html in PAGES.items():
        links = re.findall(r'<link[^>]*rel="stylesheet"[^>]*href="([^"]+)"', html)
        assert links, f"{name} links no stylesheet"
        for href in links:
            assert (FRONTEND / href).is_file(), f"{name} links {href}, which is missing"


def test_scripts_never_write_a_style_attribute_as_markup() -> None:
    for script in sorted((FRONTEND / "js").glob("*.ts")):
        text = script.read_text()
        assert not re.search(r"""setAttribute\(\s*["']style["']""", text), f"{script.name} sets a style attribute"
        assert "cssText" not in text, f"{script.name} sets cssText"
        assert not re.search(r"""createElement\(\s*["']style["']""", text), f"{script.name} makes a <style> element"
        assert not re.search(r"""style\s*=\s*\\?["']""", text), f"{script.name} writes style= into markup"
