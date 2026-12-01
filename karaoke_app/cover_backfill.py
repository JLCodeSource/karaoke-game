"""
Cover art for songs that have none: the songs a batch upload brought in without any, and every later one.

For each catalog song without a cover, in turn: the cover of the music-folder file with the same audio (matched by
SHA-256: the song's stored audio, or the file it was made from), else the online lookup (MusicBrainz and the Cover Art
Archive, through ``lookups.find_cover``), stored with the song like any imported cover. Safe to repeat: a song with a
cover is skipped, so a second run only looks again for the songs that were not found.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import httpx

from catalog import CatalogStore
from music_scan import MusicScanner
from store import SongStore

Outcome = Literal["from_folder", "found_online", "not_found", "skipped", "failed"]


@dataclass(frozen=True)
class CoverResult:
    song_id: str
    title: str
    outcome: Outcome
    reason: str | None = None  # why it failed, or why nothing was found


@dataclass
class CoverSummary:
    from_folder: int = 0
    found_online: int = 0
    not_found: int = 0
    skipped: int = 0
    failed: int = 0
    results: list[CoverResult] = field(default_factory=list)  # one per song, in the order they were done


CoverProgress = Callable[[CoverSummary, int, int], None]


async def backfill_covers(
    store: SongStore,
    catalog: CatalogStore,
    client: httpx.AsyncClient | None,
    scanner: MusicScanner | None,
    *,
    interval: float = 1.1,
    on_progress: CoverProgress | None = None,
) -> CoverSummary:
    """Find a cover for every catalog song without one (``client`` None: no online lookups; ``scanner`` None: no folder)."""
    del store, catalog, client, scanner, interval, on_progress  # stub
    return CoverSummary()
