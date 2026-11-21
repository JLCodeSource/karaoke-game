"""HTTP API of your music folder (read-only).

* ``GET /api/v1/music?q=``        the audio files in the folder, with what their tags already carry
* ``GET /api/v1/music/art?path=`` a file's cover art (embedded, or the folder's cover image)

The folder is MUSIC_ROOT inside the app (docker-compose mounts the host's MUSIC_DIR there, read-only).
"""

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel

from music_scan import MusicFile, MusicScanner, OutsideFolderError
from settings import Settings, get_settings

router = APIRouter()
MAX_LISTED = 2000

_scanners: dict[str, MusicScanner] = {}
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
    return _scanners.setdefault(settings.music_root, MusicScanner(Path(settings.music_root)))


Scanner = Annotated[MusicScanner | None, Depends(scanner_for)]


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
    items = [MusicItem(**{k: v for k, v in f.__dict__.items() if k != "size"}) for f in matching[:MAX_LISTED]]
    return MusicListing(configured=True, total=len(matching), files=items)


@router.get("/api/v1/music/art")
async def music_art(scanner: Scanner, path: Annotated[str, Query(min_length=1, max_length=1000)]) -> Response:
    if scanner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No music folder is set")
    try:
        found = await asyncio.to_thread(scanner.art, path)
    except OutsideFolderError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a path inside the music folder") from err
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover art")
    data, media_type = found
    return Response(data, media_type=media_type, headers={"Cache-Control": "private, max-age=300"})
