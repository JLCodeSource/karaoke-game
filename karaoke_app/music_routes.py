"""HTTP API of your music folder (read-only).

* ``GET /api/v1/music?q=``        the audio files in the folder, with what their tags already carry
* ``GET /api/v1/music/art?path=`` a file's cover art (embedded, or the folder's cover image)
* ``POST /api/v1/music/enrich``     ``{path}``: look up what the file lacks (timed lyrics on LRCLIB, cover art on
  MusicBrainz / Cover Art Archive). Sends the file's artist, title, album and length to those services; nothing
  is written to the file. ENRICH_ONLINE=0 switches it off.
* ``GET /api/v1/music/found-art?path=`` cover art found by enrich

The folder is MUSIC_ROOT inside the app (docker-compose mounts the host's music folder there, read-only).
"""

import asyncio
import hashlib
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

import processing
from api import (
    Cat,
    Config,
    Package,
    Pub,
    Store,
    audio_ext_or_415,
    check_content,
    check_size,
    existing_song,
    ingest_package,
)
from auth import require_host_or_key
from catalog import Catalog
from cover_backfill import usable_cover
from deps import get_lookup_client, get_music_library
from enrich import Enricher, Enrichment
from lookups import plain_lines
from lyric_formats import parse_lrc
from music_library import MusicLibrary
from music_scan import MusicFile, MusicScanner, OutsideFolderError, inside
from players_routes import same_origin
from publisher import Publisher
from settings import Settings, get_settings
from shared.schemas.song_package import SONG_ID_PATTERN, LyricItem, SongManifest
from store import SongStore, image_type

router = APIRouter()
MAX_LISTED = 2000
MAX_IMPORT = 50  # paths in one request
NOT_INSIDE = "Not a path inside the music folder"

MusicPath = Annotated[str, Field(min_length=1, max_length=1000)]  # a path in the music folder (in a body)
QueryPath = Annotated[str, Query(min_length=1, max_length=1000)]  # the same, in a query string

_scanners: dict[str, MusicScanner] = {}
_enrichers: dict[str, Enricher] = {}
_lock = asyncio.Lock()  # one scan at a time; the scanner's cache makes the next one quick


class MusicItem(BaseModel):
    path: str
    title: str
    artist: str | None
    album: str | None
    duration: float | None
    lyrics: str | None
    lyrics_from: str | None
    art_from: str | None


class MusicListing(BaseModel):
    configured: bool
    total: int
    files: list[MusicItem]


def scanner_for(settings: Annotated[Settings, Depends(get_settings)]) -> MusicScanner | None:
    if not settings.music_root:
        return None
    if settings.music_root not in _scanners:  # setdefault would build a scanner for every request and throw it away
        _scanners[settings.music_root] = MusicScanner(Path(settings.music_root))
    return _scanners[settings.music_root]


Scanner = Annotated[MusicScanner | None, Depends(scanner_for)]


def _folder(scanner: MusicScanner | None) -> MusicScanner:
    """The music folder's scanner; 404 when no folder is set."""
    if scanner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No music folder is set")
    return scanner


def _matches(item: MusicFile, words: list[str]) -> bool:
    text = " ".join(filter(None, (item.title, item.artist, item.album, item.path))).casefold()
    return all(word in text for word in words)


@router.get("/api/v1/music")
async def list_music(scanner: Scanner, q: Annotated[str | None, Query(max_length=200)] = None) -> MusicListing:
    if scanner is None:
        return MusicListing(configured=False, total=0, files=[])
    async with _lock:
        files = await asyncio.to_thread(scanner.scan)
    words = (q or "").casefold().split()
    matching = [f for f in files if _matches(f, words)]
    items = [MusicItem.model_validate(f, from_attributes=True) for f in matching[:MAX_LISTED]]  # without its size
    return MusicListing(configured=True, total=len(matching), files=items)


@router.get("/api/v1/music/art")
async def music_art(
    scanner: Scanner, path: QueryPath, library: Annotated[MusicLibrary | None, Depends(get_music_library)]
) -> Response:
    """The file's own cover art, else the one a lookup found for it."""
    folder = _folder(scanner)
    try:
        found = await asyncio.to_thread(folder.art, path)
    except OutsideFolderError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, NOT_INSIDE) from err
    if found is None and library is not None:
        stored = await library.online_cover_at(path)
        kind = image_type(stored) if stored else None
        found = (stored, kind) if stored and kind else None
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover art")
    data, media_type = found
    return Response(data, media_type=media_type, headers={"Cache-Control": "private, max-age=300"})


class EnrichRequest(BaseModel):
    path: MusicPath


class FoundLyrics(BaseModel):
    kind: str  # "synced" or "plain"
    fit: str  # "synced": the timing matches this recording; "approx": a few seconds off in length
    source: str
    matched: str
    lines: int
    preview: list[str]
    has_word_sync: bool  # LRCLIB also has word timing: POST /songs/{id}/lrclib-words stores it


class FoundArt(BaseModel):
    source: str
    url: str


class EnrichResult(BaseModel):
    path: str
    looked_for: list[str]
    lyrics: FoundLyrics | None
    art: FoundArt | None


def _enricher(scanner: MusicScanner) -> Enricher:
    key = str(scanner.root)
    if key not in _enrichers:
        _enrichers[key] = Enricher(scanner, get_lookup_client())  # the one outbound client, built without redirects (deps.py)
    return _enrichers[key]


@router.post("/api/v1/music/enrich", dependencies=[Depends(same_origin)])
async def enrich_file(
    body: EnrichRequest, scanner: Scanner, settings: Annotated[Settings, Depends(get_settings)]
) -> EnrichResult:
    folder = _folder(scanner)
    if not settings.enrich_online:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online lookups are switched off (ENRICH_ONLINE=0)")
    try:
        found = await _enricher(folder).enrich(body.path)
    except OutsideFolderError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, NOT_INSIDE) from err
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such audio file")
    lyrics = None
    if found.lyrics:
        lines = plain_lines(found.lyrics.text)
        lyrics = FoundLyrics(
            kind=found.lyrics.kind,
            fit=found.lyrics.fit,
            source="LRCLIB",
            matched=" - ".join(filter(None, (found.lyrics.artist, found.lyrics.title))),
            lines=len(lines),
            preview=lines[:4],
            has_word_sync=bool(found.lyrics.word_lines),
        )
    art = None
    if found.art:
        art = FoundArt(source="Cover Art Archive", url=f"/api/v1/music/found-art?{urlencode({'path': found.file.path})}")
    return EnrichResult(path=found.file.path, looked_for=found.looked_for, lyrics=lyrics, art=art)


@router.get("/api/v1/music/found-art")
async def found_art(scanner: Scanner, path: QueryPath) -> Response:
    art = _enricher(scanner).found_art(path) if scanner is not None else None
    if art is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover art found for this file yet")
    return Response(art.data, media_type=art.mime, headers={"Cache-Control": "private, max-age=300"})


class ImportRequest(BaseModel):
    paths: list[MusicPath] = Field(min_length=1, max_length=MAX_IMPORT)


class ImportResult(BaseModel):
    path: str
    status: Literal["imported", "already_there", "failed"]
    song_id: str | None = None
    reason: str | None = None


class ImportResults(BaseModel):
    results: list[ImportResult]


def _lyrics_of(text: str | None, found: Enrichment | None) -> tuple[list[LyricItem] | None, list[str] | None]:
    """
    The lyrics to import as (timed lines, untimed lines), at most one of them set.

    Timed lyrics win (the file's own, then LRCLIB's from a lookup); then untimed ones (the file's, then LRCLIB's).
    """
    own = list(parse_lrc(text)) if text else []
    if own:
        return own, None
    online = found.lyrics if found and found.lyrics else None
    if online and online.kind == "synced" and (timed := list(parse_lrc(online.text))):
        return timed, None
    if text and (plain := plain_lines(text)):
        return None, plain
    return None, (plain_lines(online.text) or None) if online else None


async def _package_of(file: MusicFile, audio: bytes, scanner: MusicScanner, option: str, found_cover: bytes | None) -> Package:
    """The checked package for one music file's audio; HTTPException (the upload's own checks) if not acceptable."""
    ext = audio_ext_or_415(file.path)
    await check_content(audio, ext, "audio")
    found = _enricher(scanner).cached(file)
    art = await asyncio.to_thread(scanner.art, file.path)
    cover = usable_cover(art[0] if art else found.art.data if found and found.art else found_cover)
    manifest = SongManifest(
        title=file.title[:200],
        artist=file.artist[:200] if file.artist else None,
        duration=file.duration or None,
        quality=option,
    )
    sidecar = await asyncio.to_thread(scanner.sidecar, file.path)
    if sidecar:  # timing the file came with: UltraStar words and notes skip alignment and pitch detection
        return Package(
            manifest, ext, audio, sidecar.lines, None, cover, word_lyrics=sidecar.word_lyrics, melody=sidecar.melody
        )
    timed, plain = _lyrics_of(await asyncio.to_thread(scanner.lyrics_text, file.path), found)
    return Package(manifest, ext, audio, timed, None, cover, plain)


async def _read_audio(file: MusicFile, scanner: MusicScanner, max_bytes: int) -> bytes:
    path = inside(scanner.root, file.path)
    check_size((await asyncio.to_thread(path.stat)).st_size, max_bytes, "audio")
    return await asyncio.to_thread(path.read_bytes)


async def import_one(
    path: str,
    scanner: MusicScanner,
    store: SongStore,
    publisher: Publisher,
    settings: Settings,
    catalog: Catalog,
    *,
    found_cover: bytes | None = None,
) -> ImportResult:
    try:
        file = await asyncio.to_thread(scanner.get, path)
        if file is None:
            return ImportResult(path=path, status="failed", reason="Not readable audio")
        audio_ext_or_415(file.path)
        audio = await _read_audio(file, scanner, settings.max_upload_bytes)
        source_ref = f"file:{hashlib.sha256(audio).hexdigest()}"
        known = await existing_song(catalog, source_ref)
        if known is not None:
            return ImportResult(path=path, status="already_there", song_id=known.song_id)
        ingested = await ingest_package(
            await _package_of(file, audio, scanner, settings.first_import_option, found_cover),
            source_ref,
            store=store,
            publisher=publisher,
            settings=settings,
            catalog=catalog,
        )
    except OutsideFolderError:
        return ImportResult(path=path, status="failed", reason=NOT_INSIDE)
    except HTTPException as err:
        return ImportResult(path=path, status="failed", reason=str(err.detail))
    song_id = ingested.response.song_id
    if not ingested.created:  # another import of the same file got there first
        return ImportResult(path=path, status="already_there", song_id=song_id)
    await _queue_later_options(song_id, store, publisher, settings)
    return ImportResult(path=path, status="imported", song_id=song_id)


async def _queue_later_options(song_id: str, store: SongStore, publisher: Publisher, settings: Settings) -> None:
    """Queue the import's other options after its first, fastest first: they run when no first run is waiting."""
    stored = await store.get_song(song_id)
    if stored is None:  # removed in the meantime
        return
    for option in settings.later_import_options:
        await processing.queue(
            publisher, settings, song_id, stored.audio_key, quality=option, stems_supplied=False, later=True
        )


@router.post("/api/v1/music/import", dependencies=[Depends(require_host_or_key)])  # a host or the key, from this site
async def import_songs(
    body: ImportRequest, scanner: Scanner, store: Store, publisher: Pub, settings: Config, catalog: Cat
) -> ImportResults:
    """Put the chosen songs of the music folder in the catalog, one result per path (the files are only read). API key."""
    folder = _folder(scanner)
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    return ImportResults(
        results=[await import_one(path, folder, store, publisher, settings, catalog) for path in dict.fromkeys(body.paths)]
    )


@router.get("/api/v1/songs/{song_id}/cover")
async def song_cover(song_id: str, store: Store) -> Response:
    """The cover art stored with a song (it came from the music folder or from a lookup)."""
    stored = await store.get_cover(song_id) if SONG_ID_PATTERN.fullmatch(song_id) else None
    if stored is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover art")
    data, media_type = stored
    return Response(
        data, media_type=media_type, headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
    )
