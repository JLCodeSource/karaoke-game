"""
Filling the gaps in your music files from the internet, inside the game: nothing is written to the files here.

Only what a file lacks is looked up: timed lyrics when it has none or only untimed ones, cover art when it has none.
Results are kept for the life of the process, per file version (size and modification time), so a page reload or
"find all" does not ask again.
"""

from dataclasses import dataclass, field

import httpx

from lookups import ArtFound, LyricsFound, RateLimiter, find_cover, find_lyrics
from music_scan import MusicFile, MusicScanner


@dataclass(frozen=True)
class Enrichment:
    file: MusicFile
    lyrics: LyricsFound | None
    art: ArtFound | None
    looked_for: list[str] = field(default_factory=list)  # "lyrics", "art": what the file was missing


class Enricher:
    def __init__(self, scanner: MusicScanner, client: httpx.AsyncClient, limiter: RateLimiter | None = None) -> None:
        self.scanner = scanner
        self.client = client
        self.limiter = limiter or RateLimiter(1.1)  # MusicBrainz: at most one request a second
        self._found: dict[str, tuple[int, Enrichment]] = {}

    async def enrich(self, relative: str) -> Enrichment | None:
        """What the internet has for one file's gaps; None if the file is not readable audio."""
        file = self.scanner.get(relative)
        if file is None:
            return None
        known = self._found.get(file.path)
        if known and known[0] == file.size:
            return known[1]
        wanted = [name for name, missing in (("lyrics", file.lyrics != "synced"), ("art", file.art_from is None)) if missing]
        lyrics = await find_lyrics(self.client, file.artist, file.title, file.duration) if "lyrics" in wanted else None
        if lyrics and lyrics.kind == "plain" and file.lyrics:
            lyrics = None  # untimed words are no better than the untimed words the file already has
        art = (
            await find_cover(self.client, self.limiter, file.artist, file.title, file.album, file.duration)
            if "art" in wanted
            else None
        )
        found = Enrichment(file=file, lyrics=lyrics, art=art, looked_for=wanted)
        self._found[file.path] = (file.size, found)
        return found

    def cached(self, file: MusicFile) -> Enrichment | None:
        """What an earlier lookup found for this version of the file, without asking again; None if none was made."""
        known = self._found.get(file.path)
        return known[1] if known and known[0] == file.size else None

    def found_art(self, relative: str) -> ArtFound | None:
        known = self._found.get(relative)
        return known[1].art if known else None
