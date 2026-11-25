"""Finding a song's lyrics on LRCLIB when it has none, and keeping the answer (or why there is none) on its record."""

from dataclasses import dataclass
from typing import Literal

import httpx

from catalog import CatalogStore
from store import SongStore

LookupStatus = Literal["found", "already_has", "not_found", "plain_only"]


@dataclass(frozen=True)
class LyricsOutcome:
    song_id: str
    status: LookupStatus
    reason: str | None = None
    lines: int = 0
    words: int = 0
    aligned: bool = False


async def fetch_lyrics(
    store: SongStore, catalog: CatalogStore | None, client: httpx.AsyncClient, song_id: str
) -> LyricsOutcome:
    """Look the song up on LRCLIB by artist, title and length; store synced lines (and word timing) if it has them."""
    del store, catalog, client, song_id  # stub: the behaviour comes in the next commit
    raise NotImplementedError
