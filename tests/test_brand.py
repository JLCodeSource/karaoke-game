"""The brand: the Karaoke Knight logo, in ``frontend/img/brand/``.

The mark is a microphone wearing a knight's helm, with a plume. It comes as a mark alone and as a lockup with the
wordmark, each for the dark ground, for the light ground and in one colour. ``docs/design/brand.md`` says how to use
them.
"""

import re

import pytest

from tests.frontend_support import CSS, FRONTEND, without_comments

BRAND = FRONTEND / "img" / "brand"
LOGOS = [f"{shape}{version}.svg" for shape in ("mark", "lockup") for version in ("", "-on-light", "-mono")]
DRAWN_WITH = {"svg", "title", "g", "path", "rect"}  # shapes only: no text, fonts, pictures, styles or links


def _theme_colours(theme: str) -> dict[str, str]:
    """A theme's colour tokens in tokens.css, by name: ``dark`` is ``:root``, ``light`` is its override."""
    css = without_comments((CSS / "tokens.css").read_text())
    selector = r":root" if theme == "dark" else r'\[data-theme="light"\]'
    block = re.search(selector + r"\s*\{([^}]*)\}", css)
    assert block, f"tokens.css has no {theme} theme"
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-f]{6})\b", block.group(1)))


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
    ("version", "theme", "roles"),
    [
        ("mark.svg", "dark", ["--accent", "--cool"]),
        ("lockup.svg", "dark", ["--accent", "--cool", "--ink"]),
        ("mark-on-light.svg", "light", ["--accent", "--cool"]),
        ("lockup-on-light.svg", "light", ["--accent", "--cool", "--ink"]),
        ("mark-mono.svg", "light", ["--ink"]),
        ("lockup-mono.svg", "light", ["--ink"]),
    ],
)
def test_the_logo_is_coloured_from_the_theme_it_sits_on(version: str, theme: str, roles: list[str]) -> None:
    """The palette and the logo are one thing: the helm is the accent, the plume the cool colour, the name the ink."""
    colours = _theme_colours(theme)
    assert _fills((BRAND / version).read_text()) == {colours[role] for role in roles}
