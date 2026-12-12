"""The brand: the Karaoke Knight logo, in ``frontend/img/brand/``.

The mark is a microphone wearing a knight's helm, with a plume. It comes as a mark alone and as a lockup with the
wordmark, each for the dark ground, for the light ground and in one colour. ``docs/design/brand.md`` says how to use
them. Every page carries the name and the icons: in its title, its favicon and its manifest, in the header where it
has one, and on the party screen before and between songs.
"""

import re

import pytest

from tests.frontend_support import CSS, FRONTEND, PAGES, rule, site_header, theme

BRAND = FRONTEND / "img" / "brand"
LOGOS = [f"{shape}{version}.svg" for shape in ("mark", "lockup") for version in ("", "-on-light", "-mono")]
# The brand's accent is brass (docs/design/brand.md). The logo leads: tokens.css still holds the accent it had before
# the brand, and karaoke-frontend-ds-colour-roles sets --accent to these values. When it has, drop this and the test
# reads the accent from the theme like the other roles.
BRASS = {"dark": {"--accent": "#f2c14e"}, "light": {"--accent": "#8a5a00"}}
DRAWN_WITH = {"svg", "title", "g", "path", "rect"}  # shapes only: no text, fonts, pictures, styles or links


def _fills(svg: str) -> set[str]:
    return set(re.findall(r'fill="(#[0-9a-f]{6})"', svg))


@pytest.mark.parametrize("name", LOGOS)
def test_the_logo_comes_in_each_version(name: str) -> None:
    assert (BRAND / name).is_file(), f"frontend/img/brand/{name} is missing"


@pytest.mark.parametrize("name", LOGOS)
def test_the_logo_is_drawn_with_paths_alone(name: str) -> None:
    svg = (BRAND / name).read_text()
    elements = set(re.findall(r"<([a-zA-Z][\w:-]*)", svg))
    assert elements <= DRAWN_WITH, f"{name} uses {sorted(elements - DRAWN_WITH)}"
    for borrowed in ("font", "href", "style"):
        assert borrowed not in svg, f"{name} leans on a {borrowed}"
    assert 'aria-label="Karaoke Knight"' in svg, f"{name} does not say what it is"


@pytest.mark.parametrize(
    ("version", "ground", "roles"),
    [
        ("mark.svg", "dark", ["--accent", "--cool"]),
        ("lockup.svg", "dark", ["--accent", "--cool", "--ink"]),
        ("mark-on-light.svg", "light", ["--accent", "--cool"]),
        ("lockup-on-light.svg", "light", ["--accent", "--cool", "--ink"]),
        ("mark-mono.svg", "light", ["--ink"]),
        ("lockup-mono.svg", "light", ["--ink"]),
    ],
)
def test_the_logo_is_coloured_from_the_theme_it_sits_on(version: str, ground: str, roles: list[str]) -> None:
    """The palette and the logo are one thing: the helm is the accent, the plume the cool colour, the name the ink."""
    colours = theme(ground) | BRASS[ground]
    assert _fills((BRAND / version).read_text()) == {colours[role] for role in roles}


# What each page's <head> links, by rel: the favicon (an ICO for browsers that take no SVG), the icon a phone puts on
# its home screen, and the manifest that names the app and its Android icons.
ICON_LINKS = {
    "icon": ["favicon.ico", "favicon.svg"],
    "apple-touch-icon": ["apple-touch-icon.png"],
    "manifest": ["manifest.webmanifest"],
}


def _linked(html: str, rel: str) -> list[str]:
    return re.findall(rf'<link rel="{rel}" href="([^"]+)"', html)


@pytest.mark.parametrize("name", sorted(PAGES))
def test_every_page_links_the_favicon_and_the_manifest(name: str) -> None:
    root = "/" if name == "404.html" else ""  # the 404 page is served at any depth, so it links from the root
    for rel, files in ICON_LINKS.items():
        assert _linked(PAGES[name], rel) == [root + file for file in files], f"{name}: its {rel} links"
        for file in files:
            assert (FRONTEND / file).is_file(), f"frontend/{file} is missing"


@pytest.mark.parametrize("name", sorted(PAGES))
def test_every_page_title_ends_with_the_product_name(name: str) -> None:
    title = re.search(r"<title>([^<]*)</title>", PAGES[name])
    assert title, f"{name} has no title"
    assert re.fullmatch(r"\S.* · Karaoke Knight", title.group(1)), f"{name} is titled {title.group(1)!r}"


def test_the_header_shows_the_mark_and_the_name() -> None:
    headed = {name: html for name, html in PAGES.items() if 'class="site-header"' in html}
    assert headed, "no page has the site header"
    for name, html in headed.items():
        assert '<a class="site-name" href="./">Karaoke Knight</a>' in site_header(html), f"{name}: the header's name"
    shared = (CSS / "ui.css").read_text()
    mark = rule(shared, ".site-name::before")
    assert 'mask: url("../img/brand/mark-mono.svg")' in mark, "the header draws the one-colour mark as a mask"
    assert "background: currentColor" in mark, "the mark takes the name's colour, the theme's accent"
    assert "var(--accent)" in rule(shared, ".site-name")


@pytest.mark.parametrize("state", ["tv-idle", "tv-start-box"])
def test_the_party_screen_shows_the_lockup_before_and_between_songs(state: str) -> None:
    box = re.search(rf'<div id="{state}"[^>]*>(.*?)</div>', PAGES["player.html"], re.S)
    assert box, f"player.html has no #{state}"
    assert '<img class="brand-lockup" src="img/brand/lockup.svg" alt="Karaoke Knight">' in box.group(1)
