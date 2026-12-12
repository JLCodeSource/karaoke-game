"""WCAG 2.2 AA checks on the pages' markup and styles (karaoke-frontend.18, design audit X4 and N2).

axe ran over every page in the design audit. These pin what it found, so a page can't slip back.
"""

import re

from tests.frontend_support import CSS, PAGES


def test_every_table_header_names_its_column() -> None:
    """WCAG 1.3.1: a screen reader reads a column's header with each cell, so none may be empty."""
    for name, html in PAGES.items():
        for header in re.findall(r"<th\b[^>]*>(.*?)</th>", html, flags=re.S):
            text = re.sub(r"<[^>]+>", "", header).strip()
            labelled = re.search(r"<input\b[^>]*\baria-label=\"[^\"]+\"", header)
            assert text or labelled, f"{name} has an empty column header"


def _rule(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector list starts with ``selector``."""
    match = re.search(r"(?:^|\})\s*" + re.escape(selector) + r"[^{]*\{([^}]*)\}", css)
    assert match, f"no rule for {selector}"
    return match.group(1)


def _sizes(declarations: str, prop: str) -> str:
    match = re.search(rf"(?:^|;)\s*{prop}\s*:\s*([^;]+)", declarations)
    return match.group(1).strip() if match else ""


TARGET = "var(--target)"  # WCAG 2.5.8 at AA: a pointer target at least 24 by 24 px


def test_the_target_token_is_24_px() -> None:
    assert re.search(r"--target:\s*1\.5rem;", (CSS / "tokens.css").read_text())


def test_checkboxes_and_radios_are_at_least_24_px() -> None:
    """Design audit X4: Your music's checkboxes were 20x13 px and the player's Fair rotation 13x13."""
    rule = _rule((CSS / "ui.css").read_text(), 'input[type="checkbox"], input[type="radio"]')
    assert _sizes(rule, "width") == TARGET, rule
    assert _sizes(rule, "height") == TARGET, rule


def test_the_melody_legend_tells_its_marks_apart_by_shape_not_only_colour() -> None:
    """Design audit N2, WCAG 1.4.1: note, suspect, selected and vocal were four colour squares."""
    css = (CSS / "melody.css").read_text()
    shapes = {}
    for mark in ("note", "suspect", "selected", "vocal"):
        rule = _rule(css, f".swatch-{mark}")
        shapes[mark] = re.sub(r"background(?:-color)?\s*:[^;]+;?", "", rule).strip()
    assert len(set(shapes.values())) == len(shapes), f"marks told apart only by colour: {shapes}"


def test_the_playing_pages_room_under_its_phone_bar_is_the_bars_own_height() -> None:
    """Design review 2: a guessed 7rem under a three-row bar hid the last 90 px; the two must come from one value."""
    css = (CSS / "player.css").read_text()
    phone = css[css.index("@media (max-width: 600px)") :]
    assert "--bar: calc(var(--tap) + 2 * var(--space-2))" in phone, "the bar's height is one custom property"
    # "body > main" sets the page's padding, so a bare "main" rule loses to it and reserves nothing
    assert re.search(r"body > main \{ padding-bottom: calc\(var\(--bar\)", phone), "the page's room comes from it"
    assert re.search(r"\.transport \{[^}]*height: (?:calc\()?var\(--bar\)", phone), "and so does the bar"
