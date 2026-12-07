"""Timed lyrics for indexed files from LRCLIB, after sidecars and tags have had their say.

Only files that have no timed lyrics yet are looked up, one request each at the limiter's pace, a bounded number per call.
Every answer, found or not, is remembered on the file's row (and a rescan of a changed file forgets it), so LRCLIB is asked
about a file once a week at most. A request that fails (timeout, 5xx, 429) is not an answer: the file stays unchecked and
is tried again next time, and a run whose requests fail several times in a row stops early. The log says how many files
were checked, never which.
"""

import logging
from dataclasses import dataclass

import httpx

from lookups import LookupFailedError, RateLimiter, find_lyrics_or_fail
from music_library import MusicLibrary
from shared.utils.logger import logger

logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO line for each request carries the song's artist and title

MAX_CONSECUTIVE_FAILURES = 3  # failed requests in a row that end a run: LRCLIB looks down, so stop asking


@dataclass(frozen=True)
class LookupCounts:
    checked: int = 0
    found: int = 0
    remaining: int = 0
    failed: int = 0  # requests that failed: those files are still waiting


async def look_up_lyrics(
    library: MusicLibrary,
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    *,
    folder_id: int | None = None,
    limit: int = 20,
) -> LookupCounts:
    """Ask LRCLIB about up to ``limit`` files without timed lyrics; how many were checked, found, and are still waiting."""
    due, waiting = await library.due_for_lookup(folder_id, limit)
    checked = found = failed = in_a_row = 0
    for file in due:
        await limiter.wait()
        try:
            lyrics = await find_lyrics_or_fail(client, file.artist, file.title, file.duration)
        except LookupFailedError:
            failed += 1  # left unchecked: the next lookup asks again
            in_a_row += 1
            if in_a_row >= MAX_CONSECUTIVE_FAILURES:
                break
            continue
        in_a_row = 0
        checked += 1
        found += await library.record_lookup(file.file_id, lyrics)
    remaining = waiting - checked
    logger.info("lyrics lookup: %d checked, %d found, %d failed, %d waiting", checked, found, failed, remaining)
    return LookupCounts(checked=checked, found=found, remaining=remaining, failed=failed)
