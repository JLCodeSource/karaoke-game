"""The TV, read from a sofa about 3 m away (karaoke-frontend.14, design audit T1 to T4).

Font sizes are worked out as a 1920x1080 TV shows them: every size the TV page or the player's TV frame (``body.tv``)
sets must come to at least 28 px there, the floor the audit gives for body text on a TV.
"""

import re

import pytest

from tests.frontend_support import CSS, PAGES, without_comments

TV_WIDTH, TV_HEIGHT, ROOT_PX = 1920, 1080, 16
FLOOR_PX = 28


def _split(value: str, sep: str = ",") -> list[str]:
    """A CSS value split at the top-level separator, outside any brackets; empty pieces dropped."""
    parts, depth, current = [], 0, ""
    for ch in value.strip():
        depth += ch == "("
        depth -= ch == ")"
        if ch == sep and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += ch
    return [part for part in [*parts, current] if part.strip()]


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


# Many TVs crop the picture's edges (overscan). Keeping everything 3.5% in from each edge (the "action safe" area of
# broadcast practice) means nothing the room needs is cut off.
SAFE = 0.035


def _padding(sheet: str, selector: str) -> tuple[float, float]:
    """The (vertical, horizontal) padding a rule sets, in px on a 1080p TV; the smaller side of each."""
    padding = re.search(r"padding:\s*([^;]+)", _block(sheet, selector))
    assert padding, f"{selector} sets no padding"
    sides = [px_on_tv(side) or 0 for side in _split(padding.group(1), " ")]
    top, right, bottom, left = _four(sides)
    return min(top, bottom), min(left, right)


def _four(sides: list[float]) -> tuple[float, float, float, float]:
    """Top, right, bottom and left from a padding shorthand's one to four values."""
    if len(sides) == 1:
        return sides[0], sides[0], sides[0], sides[0]
    if len(sides) == 2:
        return sides[0], sides[1], sides[0], sides[1]
    if len(sides) == 3:
        return sides[0], sides[1], sides[2], sides[1]
    return sides[0], sides[1], sides[2], sides[3]


@pytest.mark.parametrize("selector", ["#tv-root", "#tv-start-box"])
def test_the_tv_screens_keep_clear_of_the_overscan(selector: str) -> None:
    vertical, horizontal = _padding("tv.css", selector)
    assert vertical >= SAFE * TV_HEIGHT, f"{selector}: {vertical:.0f}px from the top and bottom, under {SAFE:.1%}"
    assert horizontal >= SAFE * TV_WIDTH, f"{selector}: {horizontal:.0f}px from the sides, under {SAFE:.1%}"


def test_the_idle_screen_points_at_the_code_to_scan() -> None:
    # from the sofa the way in is the code in the corner, not a phone app nobody has opened yet
    idle = re.search(r'<div id="tv-idle">(.*?)</span>', PAGES["tv.html"], re.S)  # to the end of its words
    assert idle, "tv.html has no idle screen"
    assert re.search(r"[Ss]can the code", idle.group(1)), f"the idle screen does not point at the code: {idle.group(1)}"


# Motion on the TV (design audit T5): a room that asks for reduced motion gets none. A transition timed by the tokens
# (--fast, --slow) stops through them; any other needs a reduced-motion rule of its own for the same element.
REDUCED = re.compile(r"@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}")


def _moving(sheet: str) -> list[tuple[str, str]]:
    css = without_comments((CSS / sheet).read_text())
    outside = REDUCED.sub("", css)
    return [
        (sheet, selector.strip())
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", outside)
        if re.search(r"(transition|animation)\s*:", body) and not re.search(r"var\(--(fast|slow)\)", body)
        for selector in selectors.split(",")
    ]


def _stilled(sheet: str) -> set[str]:
    css = without_comments((CSS / sheet).read_text())
    return {
        selector.strip()
        for block in REDUCED.findall(css)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", block)
        if re.search(r"(transition|animation)\s*:\s*none", body)
        for selector in selectors.split(",")
    }


@pytest.mark.parametrize(("sheet", "selector"), [*_moving("tv.css"), *_moving("player.css")])
def test_every_tv_transition_stops_for_reduced_motion(sheet: str, selector: str) -> None:
    assert selector in _stilled(sheet), f"{sheet} {selector} moves even when the room asks for reduced motion"


def test_the_idle_screens_code_is_big_enough_to_scan_across_the_room() -> None:
    # a phone camera reads a code from about ten times its width: 40% of a 55" TV's height is about 27 cm, so 2.7 m
    width = re.search(r"(?<![-\w])width:\s*([^;]+)", _block("tv.css", "#tv-idle .qr"))
    assert width, "#tv-idle .qr sets no width"
    px = px_on_tv(width.group(1)) or 0
    assert px >= 0.4 * TV_HEIGHT, f"the idle screen's code is {px:.0f}px across on a 1080p TV, under 40% of its height"
