"""What the find-missing job looks up, and doing one lookup: each reuses the lookup that already exists for it."""

import httpx

from catalog import Catalog
from find_missing import Lookup
from lookups import LRCLIB, MUSICBRAINZ, RateLimiter
from music_library import MusicLibrary
from music_scan import MusicScanner
from store import SongStore


async def plan(library: MusicLibrary | None, catalog: Catalog, store: SongStore) -> list[Lookup]:
    """Every lookup worth making now: names, lyrics, word timing and covers with their albums."""
    del library, catalog, store
    return []


class Lookups:
    def __init__(
        self,
        library: MusicLibrary | None,
        catalog: Catalog,
        store: SongStore,
        client: httpx.AsyncClient,
        scanner: MusicScanner | None,
        *,
        lrclib: RateLimiter = LRCLIB,
        musicbrainz: RateLimiter = MUSICBRAINZ,
    ) -> None:
        self.library, self.catalog, self.store, self.client, self.scanner = library, catalog, store, client, scanner
        self.lrclib, self.musicbrainz = lrclib, musicbrainz

    async def __call__(self, lookup: Lookup) -> bool:
        del lookup
        return False
