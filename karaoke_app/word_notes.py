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
    source: Literal["aligned", "lrclib", "file", "ultrastar"]  # whose word timing the words carry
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


def _owners(words: Sequence[LyricItem], notes: Sequence[MelodyNote]) -> list[list[int]]:
    """For each word the indexes of the notes that belong to it: a note goes to the word it overlaps most (the earlier
    one on a tie), and to none when it overlaps no word. Notes are listed in time order."""
    owned: list[list[int]] = [[] for _ in words]
    for note_index in sorted(range(len(notes)), key=lambda i: notes[i].start):
        overlaps = [_overlap(notes[note_index], word.start, word.duration) for word in words]
        if overlaps and (best := max(overlaps)) > 0:
            owned[overlaps.index(best)].append(note_index)
    return owned


def map_words_to_notes(lyrics: TimedLyrics, notes: Sequence[MelodyNote], offset: float = 0.0) -> list[WordNotes]:
    """Every word of the lyrics (its times moved by ``offset``) with its notes and a syllable on each."""
    placed = [
        (line_index, LyricItem(text=word.text, start=word.start + offset, duration=word.duration))
        for line_index, line in enumerate(lyrics.lines)
        for word in line.words
    ]
    owners = _owners([word for _, word in placed], notes)
    return [
        WordNotes(
            text=word.text,
            start=word.start,
            duration=word.duration,
            line=line_index,
            notes=owned,
            syllables=_syllables(word.text, owned),
        )
        for (line_index, word), owned in zip(placed, owners, strict=True)
    ]
