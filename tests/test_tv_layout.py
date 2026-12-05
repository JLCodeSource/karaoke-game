"""The TV, read from a sofa about 3 m away (karaoke-frontend.14, design audit T1 to T4).

Font sizes are worked out as a 1920x1080 TV shows them: every size the TV page or the player's TV frame (``body.tv``)
sets must come to at least 28 px there, the floor the audit gives for body text on a TV.
"""

import re

import pytest

from tests.frontend_support import CSS, without_comments

TV_WIDTH, TV_HEIGHT, ROOT_PX = 1920, 1080, 16
FLOOR_PX = 28


def _split(args: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for ch in args:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    return [*parts, current]


def px_on_tv(value: str) -> float | None:
    """A CSS length as pixels on a 1080p TV, or None for one relative to its parent (em, %)."""
    value = value.strip()
    if function := re.fullmatch(r"(clamp|min|max)\((.*)\)", value):
        args = [px_on_tv(part) for part in _split(function.group(2))]
        if any(arg is None for arg in args):
            return None
        sizes = [arg for arg in args if arg is not None]
        if function.group(1) == "clamp":
            low, preferred, high = sizes
            return max(low, min(preferred, high))
        return min(sizes) if function.group(1) == "min" else max(sizes)
    length = re.fullmatch(r"([\d.]+)(rem|px|vw|vh)", value)
    if not length:
        return None
    unit = {"rem": ROOT_PX, "px": 1, "vw": TV_WIDTH / 100, "vh": TV_HEIGHT / 100}[length.group(2)]
    return float(length.group(1)) * unit


def _rules(sheet: str) -> list[tuple[str, str]]:
    css = without_comments((CSS / sheet).read_text())
    return [(selector.strip(), body) for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def _tv_font_sizes() -> list[tuple[str, str]]:
    """Every font-size the TV shows: all of tv.css, and the player's rules for its TV frame."""
    rules = [("tv.css", sel, body) for sel, body in _rules("tv.css")]
    rules += [("player.css", sel, body) for sel, body in _rules("player.css") if "body.tv" in sel]
    return [(f"{sheet} {sel}", size) for sheet, sel, body in rules for size in re.findall(r"font-size:\s*([^;]+)", body)]


@pytest.mark.parametrize(("where", "size"), _tv_font_sizes())
def test_every_tv_text_size_reads_from_the_sofa(where: str, size: str) -> None:
    px = px_on_tv(size)
    assert px is None or px >= FLOOR_PX, f"{where}: font-size {size} is {px:.1f}px on a 1080p TV, under {FLOOR_PX}px"


def _block(sheet: str, selector: str) -> str:
    bodies = [body for sel, body in _rules(sheet) if sel == selector]
    assert bodies, f"{sheet} has no rule for {selector}"
    return " ".join(bodies)


def test_the_players_tv_frame_sets_its_own_text_size() -> None:
    # the frame's text (the phone hint under the lyrics, the results) is otherwise desktop size: 13 px at 1080p
    size = re.search(r"font-size:\s*([^;]+)", _block("player.css", "body.tv"))
    assert size, "body.tv sets no font-size"
    assert (px_on_tv(size.group(1)) or 0) >= FLOOR_PX


def test_the_small_print_on_the_tv_frame_grows_with_it() -> None:
    # .hint (the phone microphone instructions) is small text everywhere else; on the TV it is body text
    assert re.search(r"font-size:\s*(1em|inherit)", _block("player.css", "body.tv .hint")), "body.tv .hint stays small"
