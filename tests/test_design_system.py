"""The shared design system: one set of tokens and one set of components, in ``frontend/css/``.

``tokens.css`` holds the custom properties (colour, type scale, spacing, radius and motion) for a dark theme, the
default, and a light one under ``[data-theme="light"]``. ``ui.css`` builds the shared components from those tokens:
buttons, inputs, cards, lists, dialogs, toasts and progress. ``components.html`` renders each one, in both themes, for
review and for screenshot tests.
"""

import colorsys
import re

import pytest

from tests.frontend_support import CSS, FRONTEND, PAGES, stylesheets, theme, without_comments

TOKENS = CSS / "tokens.css"
UI = CSS / "ui.css"
COMPONENTS_PAGE = FRONTEND / "components.html"

# Each group of tokens the components draw on, by the names they use.
TOKEN_GROUPS = {
    "colour": [
        "--bg",
        "--surface",
        "--surface-2",
        "--ink",
        "--dim",
        "--line",
        "--accent",
        "--accent-ink",
        "--cool",
        "--warn",
        "--danger",
        "--ok",
        "--link",
        "--focus",
    ],
    "type scale": ["--font", "--mono", "--text-xs", "--text-sm", "--text-md", "--text-lg", "--text-xl", "--text-2xl"],
    "spacing": ["--space-1", "--space-2", "--space-3", "--space-4", "--space-5", "--space-6"],
    "radius": ["--radius-sm", "--radius-md", "--radius-lg", "--radius-pill"],
    "motion": ["--ease", "--fast", "--slow"],
}
# Each component and the class (or element) it is drawn with.
COMPONENTS = {
    "button": r"\.btn\b",
    "primary button": r"\.btn-primary\b",
    "danger button": r"\.btn-danger\b",
    "input": r"\.input\b",
    "field label": r"\.field\b",
    "card": r"\.card\b",
    "list": r"\.list\b",
    "dialog": r"\.dialog\b",
    "toast": r"\.toast\b",
    "progress": r"\.progress\b",
}


def _defined(block: str) -> set[str]:
    return set(re.findall(r"(--[\w-]+)\s*:", block))


def test_the_dark_theme_defines_every_token() -> None:
    dark = theme("dark")
    for group, names in TOKEN_GROUPS.items():
        missing = [name for name in names if name not in dark]
        assert not missing, f"the {group} tokens lack {missing}"


def test_the_light_theme_redefines_every_colour() -> None:
    light = theme("light")
    missing = [name for name in TOKEN_GROUPS["colour"] if name not in light]
    assert not missing, f"the light theme lacks {missing}"


def test_reduced_motion_turns_the_motion_tokens_off() -> None:
    css = TOKENS.read_text()
    reduced = re.search(r"@media \(prefers-reduced-motion: reduce\)\s*\{\s*:root\s*\{([^}]*)\}", css)
    assert reduced, "tokens.css has no reduced-motion override"
    assert {"--fast", "--slow"} <= _defined(reduced.group(1))


def test_the_shared_stylesheet_draws_every_component() -> None:
    css = UI.read_text()
    for name, pattern in COMPONENTS.items():
        assert re.search(pattern + r"[^{]*\{", css), f"ui.css has no {name} ({pattern})"


def test_the_components_draw_on_the_tokens_not_raw_values() -> None:
    css = without_comments(UI.read_text())
    assert "var(--" in css
    raw = re.findall(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", css)
    assert not raw, f"ui.css uses raw colours {raw}"


def test_the_components_page_renders_each_component_in_both_themes() -> None:
    html = COMPONENTS_PAGE.read_text()
    assert stylesheets(html)[:2] == ["css/tokens.css", "css/ui.css"]
    assert 'data-theme="light"' in html
    for name, pattern in COMPONENTS.items():
        cls = pattern.removeprefix(r"\.").removesuffix(r"\b")
        assert re.search(r'class="[^"]*\b' + re.escape(cls) + r"\b", html), f"components.html shows no {name}"


RAW_COLOUR = re.compile(
    r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(|"
    r":\s*(?:white|black|red|green|blue|yellow|orange|pink|purple|grey|gray|silver|navy)\b"
)


@pytest.mark.parametrize("name", sorted(PAGES))
def test_every_page_links_the_shared_stylesheets_first(name: str) -> None:
    assert stylesheets(PAGES[name])[:2] == ["css/tokens.css", "css/ui.css"], f"{name} does not start with the shared css"


@pytest.mark.parametrize("name", sorted(PAGES))
def test_no_page_stylesheet_sets_a_raw_colour(name: str) -> None:
    for href in stylesheets(PAGES[name]):
        if href == "css/tokens.css":
            continue
        raw = RAW_COLOUR.findall(without_comments((FRONTEND / href).read_text()))
        assert not raw, f"{name}: {href} sets raw colours {raw}; use a token from css/tokens.css"


# Each page's one main action (design audit X3: no page had a primary button).
PRIMARY = {
    "add.html": "submit",
    "account.html": "sign-in",
    "player.html": "play",
    "melody.html": "save",
    "lyrics.html": "save",
    "music.html": "import-selected",
    "index.html": "process-selected",
    "lab.html": "save",
    "phone.html": "start-mic",
    "remote.html": "remote-next",
}


def test_each_page_marks_its_one_main_action_primary() -> None:
    for name, button_id in PRIMARY.items():
        primaries = re.findall(r'<button[^>]*\bid="([^"]+)"[^>]*class="[^"]*\bbtn-primary\b', PAGES[name])
        primaries += re.findall(r'<button[^>]*class="[^"]*\bbtn-primary\b[^"]*"[^>]*\bid="([^"]+)"', PAGES[name])
        assert primaries == [button_id], f"{name}: primary buttons {primaries}, want only #{button_id}"


def _luminance(colour: str) -> float:
    """WCAG relative luminance of a #rrggbb colour."""
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(fore: str, back: str) -> float:
    lighter, darker = sorted((_luminance(fore), _luminance(back)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


# Text and the ground it is read on, in the dark theme (design audit X4: axe, WCAG 1.4.3 at 4.5:1)
DARK_TEXT = [
    ("--ink", "--bg"),
    ("--ink", "--surface-2"),
    ("--dim", "--bg"),
    ("--dim", "--surface"),
    ("--dim", "--surface-2"),
    ("--lyric-unsung", "--surface-2"),  # the lines not yet sung, on the lyric panel
    ("--lyric-unsung", "--bg"),  # an unplayable song in the song list
    ("--accent-ink", "--accent"),
    ("--link", "--bg"),
]


@pytest.mark.parametrize(("fore", "back"), DARK_TEXT)
def test_text_reads_at_aa_contrast_on_its_ground(fore: str, back: str) -> None:
    dark = theme("dark")
    ratio = _contrast(dark[fore], dark[back])
    assert ratio >= 4.5, f"{fore} on {back} is {ratio:.2f}:1, under 4.5:1"


def _hue(colour: str) -> float:
    """The hue of a #rrggbb colour, in degrees."""
    red, green, blue = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(red, green, blue)[0] * 360


def _hexes(tokens: dict[str, str]) -> dict[str, str]:
    return {name: value for name, value in tokens.items() if re.fullmatch(r"#[0-9a-f]{6}", value)}


@pytest.mark.parametrize("name", ["dark", "light"])
def test_no_token_is_pink_or_magenta(name: str) -> None:
    """The brand's accent is royal violet (docs/design/brand.md): no pink is left in either theme."""
    pinks = {token: value for token, value in _hexes(theme(name)).items() if 300 <= _hue(value) <= 345}
    assert not pinks, f"the {name} theme still has pink or magenta tokens: {pinks}"


@pytest.mark.parametrize("name", ["dark", "light"])
def test_what_is_sung_or_selected_takes_the_accent(name: str) -> None:
    """Each theme says so itself: a var() set once on :root would keep the dark accent inside a light part."""
    tokens = theme(name)
    assert tokens["--sung"] == "var(--accent)"
    assert tokens["--note-selected"] == "var(--accent)"


def test_a_note_is_told_from_the_accent_by_its_hue() -> None:
    """A note waiting on the roll must not look like one being sung, which is drawn in the accent."""
    dark = theme("dark")
    apart = abs(_hue(dark["--note"]) - _hue(dark["--accent"]))
    assert apart >= 25, f"--note is {apart:.0f} degrees of hue from --accent"
    assert _contrast(dark["--note"], dark["--bg-deep"]) >= 3
    assert _contrast(dark["--note"], dark["--scene-star-near"]) >= 3


@pytest.mark.parametrize(
    ("script", "pattern", "token"),
    [
        ("roll.ts", r'\bnote: "(#[0-9a-f]{6})"', "--note"),
        ("roll.ts", r'\bactive: "(#[0-9a-f]{6})"', "--accent"),
        ("melody-page.ts", r'\bnote: "(#[0-9a-f]{6})"', "--note"),
        ("melody-page.ts", r'\bselected: "(#[0-9a-f]{6})"', "--accent"),
    ],
)
def test_the_canvases_repeat_the_tokens(script: str, pattern: str, token: str) -> None:
    """The roll and the notes page draw with colours written in their scripts (karaoke-frontend-canvas-tokens will
    read the tokens instead): until then each repeats the dark theme's value."""
    drawn = re.search(pattern, (FRONTEND / "js" / script).read_text())
    assert drawn, f"{script} has no colour matching {pattern}"
    assert drawn.group(1) == theme("dark")[token], f"{script} draws {token} as {drawn.group(1)}"
