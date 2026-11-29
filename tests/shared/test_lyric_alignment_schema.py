"""Characterisation: the lyric alignment models of shared/schemas/lyric_alignment.py."""

import pytest
from pydantic import ValidationError

from shared.schemas.lyric_alignment import AlignedLine, AlignedLyrics, WordTimedLyrics
from shared.schemas.song_package import LyricItem

LINES = [
    AlignedLine(
        text="la la",
        start=1.0,
        duration=2.0,
        words=[LyricItem(text="la", start=1.0, duration=1.0), LyricItem(text="la", start=2.0, duration=1.0)],
    ),
    AlignedLine(text="oh", start=4.0, duration=0.5, words=[LyricItem(text="oh", start=4.0, duration=0.5)]),
]


def test_line_items_drop_the_words() -> None:
    lyrics = AlignedLyrics(lines=LINES, offset=0.5, confidence=0.9)
    assert [(i.text, i.start, i.duration) for i in lyrics.line_items()] == [("la la", 1.0, 2.0), ("oh", 4.0, 0.5)]


def test_word_items_flatten_every_lines_words() -> None:
    lyrics = WordTimedLyrics(lines=LINES)
    assert [(i.text, i.start) for i in lyrics.word_items()] == [("la", 1.0), ("la", 2.0), ("oh", 4.0)]


def test_aligned_lyrics_defaults_to_the_vocal_activity_method() -> None:
    assert AlignedLyrics(lines=[], offset=0.0, confidence=0.0).method == "vocal-activity"


def test_word_timed_lyrics_defaults_to_lrclib_without_a_record() -> None:
    lyrics = WordTimedLyrics(lines=[])
    assert (lyrics.source, lyrics.record_id) == ("lrclib", None)


@pytest.mark.parametrize("confidence", [-0.1, 1.1])
def test_confidence_is_a_share(confidence: float) -> None:
    with pytest.raises(ValidationError):
        AlignedLyrics(lines=[], offset=0.0, confidence=confidence)


@pytest.mark.parametrize(("start", "duration"), [(-1.0, 1.0), (0.0, 0.0)])
def test_a_line_starts_at_or_after_zero_and_lasts(start: float, duration: float) -> None:
    with pytest.raises(ValidationError):
        AlignedLine(text="x", start=start, duration=duration, words=[])
