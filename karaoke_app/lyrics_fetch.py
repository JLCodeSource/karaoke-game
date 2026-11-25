"""Finding a song's lyrics on LRCLIB when it has none, and keeping the answer (or why there is none) on its record."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import httpx

from catalog import CatalogStore
from lookups import LyricsFound, find_lyrics, parse_lrc, plain_lines
from lyric_alignment import AlignError, align_song
from processing import NotFoundError
from shared.schemas.lyric_alignment import AlignedLine, WordTimedLyrics
from shared.schemas.song_package import LyricItem
from shared.utils.logger import logger
from store import SongStore

LookupStatus = Literal["found", "already_has", "not_found", "plain_only"]
NOT_FOUND = "LRCLIB has no lyrics for this artist and title that fit the song's length"
PLAIN_ONLY = "LRCLIB has only untimed lyrics for this song: timed to the vocals instead"


@dataclass(frozen=True)
class LyricsOutcome:
    song_id: str
    status: LookupStatus
    reason: str | None = None
    lines: int = 0
    words: int = 0
    aligned: bool = False


def word_timed(found: LyricsFound) -> WordTimedLyrics:
    """LRCLIB's word timing as the stored shape (no lines when the record has none)."""
    return WordTimedLyrics(
        record_id=found.record_id,
        lines=[
            AlignedLine(
                text=line.text,
                start=line.start,
                duration=line.duration,
                words=[LyricItem(text=w.text, start=w.start, duration=w.duration) for w in line.words],
            )
            for line in found.word_lines
        ],
    )


async def _record(
    catalog: CatalogStore | None, song_id: str, status: LookupStatus, reason: str | None, **fields: object
) -> None:
    """Keep what the lookup found (or why not) on the song's record, so the player can say so."""
    if catalog is None:
        return
    lookup = {"status": status, "reason": reason, "at": datetime.now(UTC).isoformat(timespec="seconds"), "source": "LRCLIB"}
    await catalog.update_doc(song_id, lyrics_lookup=lookup, **fields)


async def fetch_lyrics(
    store: SongStore, catalog: CatalogStore | None, client: httpx.AsyncClient, song_id: str
) -> LyricsOutcome:
    """Look the song up on LRCLIB by artist, title and length; store synced lines (and word timing) if it has them."""
    song = await store.get_song(song_id)
    if song is None:
        raise NotFoundError(song_id)
    if song.has_lyrics:
        return LyricsOutcome(song_id, "already_has")
    manifest = song.manifest
    found = await find_lyrics(client, manifest.artist, manifest.title, manifest.duration)
    if found is None:
        await _record(catalog, song_id, "not_found", NOT_FOUND)
        return LyricsOutcome(song_id, "not_found", NOT_FOUND)
    lines = parse_lrc(found.text) if found.kind == "synced" else ()
    if not lines:
        return await _keep_plain(store, catalog, song_id, found)
    await store.put_lyrics(song_id, list(lines))
    words = word_timed(found)
    if words.lines:
        await store.put_word_lyrics(song_id, words)
    aligned = await align_if_possible(store, song_id)
    await _record(catalog, song_id, "found", None, has_lyrics=True)
    return LyricsOutcome(song_id, "found", lines=len(lines), words=len(words.word_items()), aligned=aligned)


async def _keep_plain(store: SongStore, catalog: CatalogStore | None, song_id: str, found: LyricsFound) -> LyricsOutcome:
    """Only untimed lyrics: keep the lines, and time them to the vocal stem (now, or when separation ends)."""
    plain = plain_lines(found.text)
    if not plain:
        await _record(catalog, song_id, "not_found", NOT_FOUND)
        return LyricsOutcome(song_id, "not_found", NOT_FOUND)
    await store.put_plain_lyrics(song_id, plain)
    aligned = await align_if_possible(store, song_id)
    await _record(catalog, song_id, "plain_only", PLAIN_ONLY, has_lyrics=True)
    return LyricsOutcome(song_id, "plain_only", PLAIN_ONLY, lines=len(plain), aligned=aligned)


async def align_if_possible(store: SongStore, song_id: str) -> bool:
    """Align the song's lyrics to its vocal stem if it has both (a lookup before separation is aligned when that ends)."""
    if not await store.has_vocals(song_id):
        return False
    try:
        await align_song(store, song_id)
    except AlignError as err:
        logger.info("%s not aligned: %s", song_id, err)
        return False
    return True


async def fetch_in_background(store: SongStore, catalog: CatalogStore | None, client: httpx.AsyncClient, song_id: str) -> None:
    """``fetch_lyrics`` for a task nobody awaits: whatever goes wrong is logged, and the song stays as it was."""
    try:
        outcome = await fetch_lyrics(store, catalog, client, song_id)
        logger.info("lyrics for %s: %s", song_id, outcome.status)
    except Exception:  # a failed lookup must never take the ingest or the app down with it
        logger.exception("lyrics lookup for %s failed", song_id)


@dataclass(frozen=True)
class BackfillSummary:
    found: int = 0
    not_found: int = 0
    plain_only: int = 0
    skipped: int = 0
    aligned: int = 0
    failed: int = 0


async def backfill_lyrics(
    store: SongStore,
    catalog: CatalogStore,
    client: httpx.AsyncClient,
    *,
    retry_missing: bool = False,
    interval: float = 0.5,
) -> BackfillSummary:
    """Look up lyrics for every catalog song that has none."""
    del store, catalog, client, retry_missing, interval  # stub: the behaviour comes in the next commit
    raise NotImplementedError
