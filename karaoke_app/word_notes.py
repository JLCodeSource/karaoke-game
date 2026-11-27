"""Map each timed lyric word to the melody notes it overlaps (see docs/lyric-alignment.md)."""

import re
from collections.abc import Sequence
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel

from models import MelodyNote
from shared.schemas.lyric_alignment import TimedLyrics
from shared.schemas.song_package import LyricItem

VOWELS = re.compile(r"[aeiouy]+", re.IGNORECASE)


class Syllable(BaseModel):
    text: str  # empty when the note only holds the previous syllable
    note: int  # index into the melody notes


class WordNotes(BaseModel):
    text: str
    start: float
    duration: float
    line: int  # index of the lyric line the word belongs to
    notes: list[int]  # indexes into the melody notes, in time order
    syllables: list[Syllable]  # one per note


class LyricNotes(BaseModel):
    song_id: str
    source: Literal["aligned", "lrclib"]  # whose word timing the words carry
    words: list[WordNotes]


def split_syllables(text: str, count: int) -> list[str]:
    """``text`` cut into at most ``count`` pieces at the gaps between its vowel groups (a crude syllable guess)."""
    if count < 1:
        return []
    groups = list(VOWELS.finditer(text))
    cuts = [(a.end() + b.start()) // 2 for a, b in pairwise(groups)][: count - 1]
    edges = [0, *cuts, len(text)]
    return [text[a:b] for a, b in pairwise(edges)]


def _syllables(text: str, note_indexes: list[int]) -> list[Syllable]:
    pieces = split_syllables(text, len(note_indexes))
    pieces += [""] * (len(note_indexes) - len(pieces))  # the notes left over hold the last syllable
    return [Syllable(text=piece, note=note) for piece, note in zip(pieces, note_indexes, strict=True)]


def _overlap(note: MelodyNote, start: float, duration: float) -> float:
    return min(note.start + note.duration, start + duration) - max(note.start, start)


def map_words_to_notes(lyrics: TimedLyrics, notes: Sequence[MelodyNote], offset: float = 0.0) -> list[WordNotes]:
    words = [
        (line_index, LyricItem(text=word.text, start=word.start + offset, duration=word.duration))
        for line_index, line in enumerate(lyrics.lines)
        for word in line.words
    ]
    owned: dict[int, list[int]] = {i: [] for i in range(len(words))}
    for note_index in sorted(range(len(notes)), key=lambda i: notes[i].start):
        overlaps = [(_overlap(notes[note_index], word.start, word.duration), i) for i, (_, word) in enumerate(words)]
        best, owner = max(overlaps, default=(0.0, -1), key=lambda pair: pair[0])
        if best > 0:
            owned[owner].append(note_index)
    return [
        WordNotes(
            text=word.text,
            start=word.start,
            duration=word.duration,
            line=line_index,
            notes=owned[i],
            syllables=_syllables(word.text, owned[i]),
        )
        for i, (line_index, word) in enumerate(words)
    ]
