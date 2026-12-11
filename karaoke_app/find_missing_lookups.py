"""What the find-missing job looks up, and doing one lookup: each reuses the lookup that already exists for it.

A folder file that became a song is looked after as the song. A file whose name is a placeholder only has its name looked
for (the name is the host's to choose); nothing can be matched until then. A lookup that cannot be asked (timeout, 429,
5xx) raises ``LookupFailedError`` and remembers nothing.
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import httpx

from catalog import Catalog, Song
from cover_backfill import folder_cover, usable_cover
from find_missing import Lookup
from lookups import LRCLIB, MUSICBRAINZ, LyricsFound, RateLimiter, find_lyrics_or_fail, find_release_or_fail
from lyrics_fetch import keep_lyrics, song_length, word_timed
from music_library import LOOKUP_AGAIN_AFTER, MAX_PAGE_SIZE, IndexedFile, MusicLibrary
from music_scan import MusicScanner, inside
from name_finder import find_name_candidates
from name_routes import name_item
from placeholder_names import is_placeholder_title
from store import SongStore

DUE_LIMIT = 100_000  # files asked about in one plan: more than any folder holds


async def _all_files(library: MusicLibrary) -> list[IndexedFile]:
    files: list[IndexedFile] = []
    while True:
        page = await library.search(limit=MAX_PAGE_SIZE, offset=len(files))
        files += page.files
        if not page.files or len(files) >= page.total:
            return files


async def _plan_files(library: MusicLibrary) -> list[Lookup]:
    due, _ = await library.due_for_lookup(None, DUE_LIMIT)
    wants_lyrics = {f.file_id for f in due}  # not asked about lately
    planned: list[Lookup] = []
    for file in await _all_files(library):
        if file.song_id is not None:
            continue
        target = str(file.file_id)
        if file.name_unknown:
            planned.append(Lookup("file", target, "name"))
            continue
        if file.file_id in wants_lyrics:
            planned.append(Lookup("file", target, "lyrics"))
        if (file.art_from is None or not file.album) and file.artist and file.duration:
            planned.append(Lookup("file", target, "cover"))
    return planned


def _album(song: Song) -> str | None:
    album = (song.doc.model_extra or {}).get("album")
    return album if isinstance(album, str) else None


def _missed_lately(song: Song) -> bool:
    """LRCLIB had nothing for the song when it was last asked, not long ago."""
    lookup = (song.doc.model_extra or {}).get("lyrics_lookup")
    if not isinstance(lookup, dict) or lookup.get("status") != "not_found":
        return False
    return datetime.fromisoformat(str(lookup.get("at"))) > datetime.now(UTC) - LOOKUP_AGAIN_AFTER


async def _plan_songs(catalog: Catalog, store: SongStore) -> list[Lookup]:
    planned: list[Lookup] = []
    for song in await catalog.all_songs():
        target = str(song.song_id)
        if is_placeholder_title(song.doc.title):
            continue
        if not song.doc.has_lyrics:
            if not _missed_lately(song):
                planned.append(Lookup("song", target, "lyrics"))
        elif await store.get_word_lyrics(target) is None:
            planned.append(Lookup("song", target, "words"))
        searchable = bool(song.doc.artist and song.doc.duration)
        if not song.doc.has_cover or (_album(song) is None and searchable):
            planned.append(Lookup("song", target, "cover"))
    return planned


async def plan(library: MusicLibrary | None, catalog: Catalog, store: SongStore) -> list[Lookup]:
    """Every lookup worth making now: names, lyrics, word timing and covers with their albums."""
    files = await _plan_files(library) if library else []
    return files + await _plan_songs(catalog, store)


class Lookups:
    """Does one planned lookup and keeps what it finds; True when something was found."""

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
        if lookup.target == "song":
            return await self._song(lookup)
        if self.library is None:
            return False
        found = await self.library.files([int(lookup.target_id)])
        return bool(found) and await self._file(self.library, found[0], lookup)

    async def _lrclib(self, artist: str | None, title: str, duration: float | None) -> LyricsFound | None:
        await self.lrclib.wait()
        return await find_lyrics_or_fail(self.client, artist, title, duration)

    async def _file(self, library: MusicLibrary, file: IndexedFile, lookup: Lookup) -> bool:
        if lookup.kind == "name":
            return await self._file_name(library, file)
        if lookup.kind == "lyrics":
            lyrics = await self._lrclib(file.artist, file.title, file.duration)
            return bool(await library.record_lookup(file.file_id, lyrics))
        release = await find_release_or_fail(self.client, self.musicbrainz, file.artist, file.title, file.album, file.duration)
        art = usable_cover(release.art.data) if release.art and file.art_from is None else None
        album = None if file.album else release.album
        await library.record_art(file.file_id, art, album)
        return bool(art or album)

    async def _file_name(self, library: MusicLibrary, file: IndexedFile) -> bool:
        if self.scanner is None:
            return False
        root = Path(self.scanner.root)
        item = await name_item(library, root, file)
        audio = await asyncio.to_thread(inside, root, file.root_path)
        return bool(await find_name_candidates(item, audio, self.client))

    async def _song(self, lookup: Lookup) -> bool:
        song = await self.catalog.get(lookup.target_id)
        if song is None:
            return False
        if lookup.kind == "cover":
            return await self._song_cover(song)
        stored = await self.store.get_song(lookup.target_id)
        if stored is None:
            return False
        manifest = stored.manifest
        length = await song_length(self.catalog, lookup.target_id, manifest.duration)
        found = await self._lrclib(manifest.artist, manifest.title, length)
        if lookup.kind == "words":
            if found is None or not found.word_lines:
                return False
            await self.store.put_word_lyrics(lookup.target_id, word_timed(found))
            return True
        outcome = await keep_lyrics(self.store, self.catalog, lookup.target_id, found)
        return outcome.status in ("found", "plain_only")

    async def _song_cover(self, song: Song) -> bool:
        song_id = str(song.song_id)
        wanted = not song.doc.has_cover
        cover = await folder_cover(song, self.scanner) if wanted else None
        if cover is not None:
            await self._keep_cover(song_id, cover)
        album = None
        if (wanted and cover is None) or _album(song) is None:
            release = await find_release_or_fail(
                self.client, self.musicbrainz, song.doc.artist, song.doc.title, _album(song), song.doc.duration
            )
            album = None if _album(song) else release.album
            online = usable_cover(release.art.data) if release.art and wanted and cover is None else None
            if online is not None:
                await self._keep_cover(song_id, online)
                cover = online
        if album:
            await self.catalog.update_doc(song_id, album=album)
        return bool(cover or album)

    async def _keep_cover(self, song_id: str, cover: bytes) -> None:
        await self.store.put_cover(song_id, cover)
        await self.catalog.update_doc(song_id, has_cover=True)
