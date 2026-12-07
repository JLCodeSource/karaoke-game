"""Timed lyrics for indexed files from LRCLIB, after sidecars and tags (stub: nothing is looked up yet)."""

from dataclasses import dataclass

import httpx

from lookups import RateLimiter
from music_library import MusicLibrary


@dataclass(frozen=True)
class LookupCounts:
    checked: int = 0
    found: int = 0
    remaining: int = 0


async def look_up_lyrics(
    library: MusicLibrary,
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    *,
    folder_id: int | None = None,
    limit: int = 20,
) -> LookupCounts:
    del library, client, limiter, folder_id, limit
    return LookupCounts()
