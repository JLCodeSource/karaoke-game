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


def map_words_to_notes(lyrics: TimedLyrics, notes: Sequence[MelodyNote]) -> list[WordNotes]:
    ordered = sorted(range(len(notes)), key=lambda i: notes[i].start)
    mapped = []
    for line_index, line in enumerate(lyrics.lines):
        for word in line.words:
            end = word.start + word.duration
            overlapping = [i for i in ordered if notes[i].start < end and notes[i].start + notes[i].duration > word.start]
            mapped.append(
                WordNotes(text=word.text, start=word.start, duration=word.duration, line=line_index, notes=overlapping)
            )
    return mapped
