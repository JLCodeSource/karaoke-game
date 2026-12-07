"""
Cover art for songs that have none: the songs a batch upload brought in without any, and every later one.

For each catalog song without a cover, in turn: the cover of the music-folder file with the same audio (matched by
SHA-256: the song's stored audio, or the file it was made from), else the online lookup (MusicBrainz and the Cover Art
Archive, through ``lookups.find_cover``), stored with the song like any imported cover. Safe to repeat: a song with a
cover is skipped, so a second run only looks again for the songs that were not found.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import httpx

from catalog import CatalogStore, Song
from lookups import RateLimiter, find_cover
from music_scan import MusicScanner
from settings import get_settings
from shared.utils.logger import logger
from store import SongStore, image_type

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

    def add(self, result: CoverResult) -> None:
        """Record what became of one song."""
        self.results.append(result)
        match result.outcome:
            case "from_folder":
                self.from_folder += 1
            case "found_online":
                self.found_online += 1
            case "not_found":
                self.not_found += 1
            case "skipped":
                self.skipped += 1
            case "failed":
                self.failed += 1


CoverProgress = Callable[[CoverSummary, int, int], None]
COVER_FAILED = "The cover could not be fetched; the server log says why"  # never the exception: it can name hosts and paths
MUSICBRAINZ_INTERVAL = 1.1  # seconds between lookups: MusicBrainz asks for at most one request a second


async def backfill_covers(
    store: SongStore,
    catalog: CatalogStore,
    client: httpx.AsyncClient | None,
    scanner: MusicScanner | None,
    *,
    interval: float = MUSICBRAINZ_INTERVAL,
    on_progress: CoverProgress | None = None,
) -> CoverSummary:
    """
    Find a cover for every catalog song without one (``client`` None: no online lookups; ``scanner`` None: no folder).

    ``on_progress(summary so far, songs done, songs in all)`` is called up front and after each song.
    """
    limiter = RateLimiter(interval)
    summary = CoverSummary()
    rows = await catalog.all_songs()
    if on_progress:
        on_progress(summary, 0, len(rows))
    for done, row in enumerate(rows, 1):
        result = await _cover_one(store, catalog, client, scanner, limiter, row)
        summary.add(result)
        if on_progress:
            on_progress(summary, done, len(rows))
    return summary


def usable_cover(data: bytes | None) -> bytes | None:
    """The image bytes if they are a PNG, JPEG or WebP of an acceptable size; otherwise None."""
    return data if data and len(data) <= get_settings().max_cover_bytes and image_type(data) else None


async def _cover_one(
    store: SongStore,
    catalog: CatalogStore,
    client: httpx.AsyncClient | None,
    scanner: MusicScanner | None,
    limiter: RateLimiter,
    row: Song,
) -> CoverResult:
    """What became of one catalog song: its cover is stored when one was found."""
    song_id, title = str(row.song_id), row.doc.title
    if row.doc.has_cover:
        return CoverResult(song_id, title, "skipped")
    try:
        cover = await _folder_cover(row, scanner)
        if cover is not None:
            outcome: Outcome = "from_folder"
            reason = None
        else:
            cover, reason = await _online_cover(row, client, limiter)
            outcome = "found_online"
        if cover is None:
            return CoverResult(song_id, title, "not_found", reason)
        await store.put_cover(song_id, cover)
        await catalog.update_doc(song_id, has_cover=True)
    except Exception:  # one song's trouble must not stop the rest
        logger.exception("cover backfill: %s failed", song_id)
        return CoverResult(song_id, title, "failed", COVER_FAILED)
    return CoverResult(song_id, title, outcome)


async def _folder_cover(row: Song, scanner: MusicScanner | None) -> bytes | None:
    """The cover of the folder file whose audio is this song's (the stored audio, or the file it was made from)."""
    if scanner is None:
        return None
    source = row.doc.files.get("source")
    hashes = {source.sha256} if source else set()
    if row.source_ref and row.source_ref.startswith("file:"):
        hashes.add(row.source_ref.removeprefix("file:"))
    art = await asyncio.to_thread(scanner.art_for_hashes, hashes) if hashes else None
    return usable_cover(art[0]) if art else None


async def _online_cover(row: Song, client: httpx.AsyncClient | None, limiter: RateLimiter) -> tuple[bytes | None, str]:
    """The cover MusicBrainz and the Cover Art Archive have for the song, or None and why not."""
    if client is None:
        return None, "online lookups are off"
    if not row.doc.artist:
        return None, "no artist to look up"
    found = await find_cover(client, limiter, row.doc.artist, row.doc.title, None, row.doc.duration)
    if found is None:
        return None, "no cover found online"
    cover = usable_cover(found.data)
    return cover, "" if cover else "the answer was not an image"
