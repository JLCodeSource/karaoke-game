"""Which titles and artists are placeholders rather than names (placeholder_names.py)."""

import pytest

from placeholder_names import has_placeholder_name, is_placeholder_artist, is_placeholder_title


@pytest.mark.parametrize(
    "title",
    [
        "Track 01",
        "Track01",
        "track 1",
        "AudioTrack 3",
        "Audio Track 03",
        "01 - Track 1",
        "02. Track 02",
        "Unknown",
        "",
        "  ",
        None,
    ],
)
def test_placeholder_titles(title: str | None) -> None:
    assert is_placeholder_title(title)


@pytest.mark.parametrize("title", ["Blue Harbour", "Trackside Blues", "Track Star", "99 Red Balloons", "Unknown Pleasures"])
def test_real_titles_are_not_placeholders(title: str) -> None:
    assert not is_placeholder_title(title)


@pytest.mark.parametrize("artist", ["Unknown Artist", "unknown", "<unknown>", "[Unknown]", "", None])
def test_placeholder_artists(artist: str | None) -> None:
    assert is_placeholder_artist(artist)


def test_real_artists_are_not_placeholders() -> None:
    assert not is_placeholder_artist("The Paper Lanterns")
    assert not is_placeholder_artist("Unknown Mortal Orchestra")


def test_a_name_is_a_placeholder_when_either_half_is() -> None:
    assert has_placeholder_name("Track 01", "The Paper Lanterns")
    assert has_placeholder_name("Blue Harbour", "Unknown Artist")
    assert has_placeholder_name("Blue Harbour", None)
    assert not has_placeholder_name("Blue Harbour", "The Paper Lanterns")
