"""The pages carry no inline style, so the policy's ``style-src`` can be ``'self'`` alone.

``<style>`` blocks and ``style=`` attributes are what ``'unsafe-inline'`` was there for. A page's rules live in a
stylesheet under ``frontend/css/`` and the page links it; scripts may still set ``element.style`` (that is CSSOM, which
the policy allows) but never write a ``style`` attribute as markup.
"""

import re

import pytest

from tests.frontend_support import CSS, FRONTEND, PAGES, stylesheets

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
        links = stylesheets(html)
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


# The phone's pages on a notched phone (karaoke-frontend.15): the page reaches the screen's edges (viewport-fit=cover), so
# it keeps its own controls clear of the notch and the home bar with the safe-area insets.
@pytest.mark.parametrize(("page", "sheet"), [("remote.html", "remote.css"), ("phone.html", "phone.css")])
def test_the_phone_pages_keep_clear_of_the_notch_and_home_bar(page: str, sheet: str) -> None:
    viewport = re.search(r'<meta name="viewport" content="([^"]+)"', PAGES[page])
    assert viewport, f"{page} has no viewport"
    assert "viewport-fit=cover" in viewport.group(1), f"{page} does not reach the screen's edges"
    css = (CSS / sheet).read_text()
    for side in ("left", "right", "bottom"):
        assert f"env(safe-area-inset-{side}" in css, f"{sheet} ignores the safe area on the {side}"


def test_the_remote_says_what_fair_rotation_does() -> None:
    # design audit R2: a bare "Fair rotation" box leaves a guest guessing; the line under it says what ticking it does
    remote = PAGES["remote.html"]
    box = re.search(r'<input id="remote-fair"[^>]*>', remote)
    assert box, "remote.html has no fair rotation box"
    described = re.search(r'aria-describedby="([^"]+)"', box.group(0))
    assert described, "the fair rotation box is not described"
    hint = re.search(r'id="' + described.group(1) + r'"[^>]*>([^<]+)<', remote)
    assert hint, f"remote.html has no #{described.group(1)}"
    assert re.search(r"before everyone", hint.group(1)), f"the hint does not say what fair rotation does: {hint.group(1)}"
