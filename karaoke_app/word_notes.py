"""Map each timed lyric word to the melody notes it overlaps (see docs/lyric-alignment.md)."""

from collections.abc import Sequence

from pydantic import BaseModel

from models import MelodyNote
from shared.schemas.lyric_alignment import TimedLyrics


class WordNotes(BaseModel):
    text: str
    start: float
    duration: float
    line: int  # index of the lyric line the word belongs to
    notes: list[int]  # indexes into the melody notes, in time order


def map_words_to_notes(lyrics: TimedLyrics, notes: Sequence[MelodyNote], offset: float = 0.0) -> list[WordNotes]:
    raise NotImplementedError
