"""
How hard a song is to sing, from its melody notes: 1 to 5 stars, and the facts behind them.

One star to start with, and one more for each of: a wide range (over an octave and a half; two for over two
octaves), a high top note (above E5), fast singing (over 4 notes a second; two for over 6) and a long held note
(over 4 seconds). The lowest and highest notes ignore the outer 5% of notes, so detection slips are not
taken for the song's top note.
"""

from typing import Any, Protocol

from pydantic import BaseModel

from catalog import CatalogStore

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
TRIM = 0.05  # fraction of notes ignored at each end of the range (octave slips in note detection)
HIGH_NOTE = 76  # E5


class MelodySource(Protocol):
    """Where a song's notes come from (SongStore)."""

    async def get_melody(self, song_id: str) -> list[dict[str, Any]] | None: ...


class Difficulty(BaseModel):
    stars: int
    lowest: str
    highest: str
    range_semitones: int
    notes_per_second: float
    longest_note: float


def note_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


async def rate_song(store: MelodySource, catalog: CatalogStore, song_id: str) -> Difficulty | None:
    """Rate a song from its stored melody and record it in the catalog; None when it has no melody yet."""
    notes = await store.get_melody(song_id)
    found = rate(notes or [])
    if found is not None:
        await catalog.update_doc(song_id, difficulty=found.model_dump())
    return found


async def rate_unrated(store: MelodySource, catalog: CatalogStore) -> int:
    """Rate every finished song that has no rating yet (songs from before ratings existed). Returns how many."""
    rated = 0
    for song in await catalog.songs_with_status("completed"):
        if song.doc.difficulty is None and await rate_song(store, catalog, str(song.song_id)) is not None:
            rated += 1
    return rated


def rate(notes: list[dict[str, Any]]) -> Difficulty | None:
    """The difficulty of a melody, or None when it has no notes to judge."""
    sung = [n for n in notes if float(n.get("duration", 0)) > 0 and isinstance(n.get("pitch"), int | float)]
    if not sung:
        return None
    pitches = sorted(round(float(n["pitch"])) for n in sung)
    cut = int(len(pitches) * TRIM)
    low, high = pitches[cut], pitches[len(pitches) - 1 - cut]
    span = high - low
    starts = [float(n["start"]) for n in sung]
    ends = [float(n["start"]) + float(n["duration"]) for n in sung]
    seconds = max(ends) - min(starts)
    per_second = len(sung) / seconds if seconds > 0 else 0.0
    longest = max(float(n["duration"]) for n in sung)

    stars = 1
    stars += 2 if span > 24 else 1 if span > 18 else 0
    stars += 1 if high > HIGH_NOTE else 0
    stars += 2 if per_second > 6 else 1 if per_second > 4 else 0
    stars += 1 if longest > 4 else 0
    return Difficulty(
        stars=min(5, stars),
        lowest=note_name(low),
        highest=note_name(high),
        range_semitones=span,
        notes_per_second=round(per_second, 2),
        longest_note=round(longest, 2),
    )
