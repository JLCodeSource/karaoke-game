"""Map each timed lyric word to the melody notes it overlaps (see docs/lyric-alignment.md)."""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from models import MelodyNote
from shared.schemas.lyric_alignment import TimedLyrics


class Syllable(BaseModel):
    text: str  # empty when the note only holds the previous syllable
    note: int  # index into the melody notes


class WordNotes(BaseModel):
    text: str
    start: float
    duration: float
    line: int  # index of the lyric line the word belongs to
    notes: list[int]  # indexes into the melody notes, in time order
    syllables: list[Syllable] = Field(default_factory=list)  # one per note


def _overlap(note: MelodyNote, start: float, duration: float) -> float:
    return min(note.start + note.duration, start + duration) - max(note.start, start)


def map_words_to_notes(lyrics: TimedLyrics, notes: Sequence[MelodyNote]) -> list[WordNotes]:
    words = [(line_index, word) for line_index, line in enumerate(lyrics.lines) for word in line.words]
    owned: dict[int, list[int]] = {i: [] for i in range(len(words))}
    for note_index in sorted(range(len(notes)), key=lambda i: notes[i].start):
        overlaps = [(_overlap(notes[note_index], word.start, word.duration), i) for i, (_, word) in enumerate(words)]
        best, owner = max(overlaps, default=(0.0, -1), key=lambda pair: pair[0])
        if best > 0:
            owned[owner].append(note_index)
    return [
        WordNotes(text=word.text, start=word.start, duration=word.duration, line=line_index, notes=owned[i])
        for i, (line_index, word) in enumerate(words)
    ]
