"""Upload of an UltraStar song: ``POST /api/v1/songs/ultrastar``.

Send the song's ``.txt`` with its ``audio`` (and optionally a ``cover``), or an ``archive``: a zip of an UltraStar song
folder. The lyrics, their word timing and the notes come from the file, so the song skips pitch detection and
alignment; it is still separated into stems for its backing track. The zip is read in memory, member by member and
within limits: nothing in it is ever written to a path.
"""

import asyncio
import io
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import ValidationError

from api import (
    SOURCE_REF_PATTERN,
    Cat,
    Config,
    Package,
    Pub,
    Store,
    _read_limited,
    audio_ext_or_415,
    check_content,
    existing_song,
    ingest_package,
)
from auth import require_host_or_key
from cover_backfill import usable_cover
from models import IngestResponse
from settings import Settings
from shared.schemas.song_package import AUDIO_EXTENSIONS, SongManifest
from ultrastar import UltraStarError, UltraStarSong, parse_ultrastar

router = APIRouter()
MAX_MEMBERS = 200  # files in an uploaded zip


@dataclass(frozen=True)
class Folder:
    """What an uploaded song folder holds: its song file, its audio, and its cover if it has one."""

    txt: bytes
    audio: bytes
    audio_name: str
    cover: bytes | None


def _refuse(detail: str, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> NoReturn:
    raise HTTPException(code, detail)


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int, name: str) -> bytes:
    """One file of the zip, at most ``limit`` bytes unpacked (the sizes the zip declares are not trusted)."""
    if info.file_size > limit:
        _refuse(f"{name} is larger than the {limit:,} byte limit", status.HTTP_413_CONTENT_TOO_LARGE)
    with archive.open(info) as member:
        data = member.read(limit + 1)
    if len(data) > limit:
        _refuse(f"{name} is larger than the {limit:,} byte limit", status.HTTP_413_CONTENT_TOO_LARGE)
    return data


def _song_file(archive: zipfile.ZipFile, files: list[zipfile.ZipInfo], settings: Settings) -> tuple[bytes, UltraStarSong]:
    """The first ``.txt`` of the folder that is an UltraStar song (a folder may hold other text files)."""
    for info in files:
        if PurePosixPath(info.filename).suffix.lower() == ".txt":
            data = _read_member(archive, info, settings.max_lyrics_bytes, "the song file")
            try:
                return data, parse_ultrastar(data, max_bytes=settings.max_lyrics_bytes)
            except UltraStarError:
                continue
    _refuse("the zip holds no UltraStar song file (.txt)")


def _named(files: list[zipfile.ZipInfo], name: str | None) -> zipfile.ZipInfo | None:
    """The file whose own name (never its folder) is ``name``, ignoring case."""
    wanted = PurePosixPath(name.replace("\\", "/")).name.lower() if name else None
    return next((info for info in files if wanted and PurePosixPath(info.filename).name.lower() == wanted), None)


def unpack(data: bytes, settings: Settings) -> Folder:
    """The parts of an UltraStar song folder in a zip; HTTP errors when it is not one or is too large."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_MEMBERS:
                _refuse(f"the zip holds more than {MAX_MEMBERS} files")
            files = [info for info in infos if not info.is_dir()]
            txt, song = _song_file(archive, files, settings)
            audios = [info for info in files if PurePosixPath(info.filename).suffix.lower() in AUDIO_EXTENSIONS]
            audio = _named(audios, song.audio) or (audios[0] if len(audios) == 1 else None)
            if audio is None:
                _refuse("the zip has no audio file the song names (or no single audio file)")
            art = _named(files, song.cover)
            return Folder(
                txt=txt,
                audio=_read_member(archive, audio, settings.max_upload_bytes, "audio"),
                audio_name=audio.filename,
                cover=_read_member(archive, art, settings.max_cover_bytes, "cover") if art else None,
            )
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error):
        _refuse("the archive is not a readable zip")


async def _folder(
    archive: UploadFile | None, txt: UploadFile | None, audio: UploadFile | None, cover: UploadFile | None, settings: Settings
) -> Folder:
    if archive is not None:
        return await asyncio.to_thread(unpack, await _read_limited(archive, settings.max_upload_bytes, "archive"), settings)
    if txt is None or audio is None:
        _refuse("send an archive, or a txt together with its audio")
    return Folder(
        txt=await _read_limited(txt, settings.max_lyrics_bytes, "txt"),
        audio=await _read_limited(audio, settings.max_upload_bytes, "audio"),
        audio_name=audio.filename or "",
        cover=await _read_limited(cover, settings.max_cover_bytes, "cover") if cover is not None else None,
    )


async def _package(folder: Folder, quality: str, settings: Settings) -> Package:
    try:
        song = parse_ultrastar(folder.txt, max_bytes=settings.max_lyrics_bytes)
    except UltraStarError as err:
        _refuse(f"The UltraStar file could not be read: {err}")
    lines = song.lyric_lines()
    if not lines:
        _refuse("The UltraStar file has no words to sing")
    ext = audio_ext_or_415(folder.audio_name)
    await check_content(folder.audio, ext, "audio")
    try:
        manifest = SongManifest(
            title=song.title[:200],
            artist=song.artist and song.artist[:200],
            language=song.language and song.language[:16],
            quality=quality,
        )
    except ValidationError as err:
        _refuse(f"The song's details are not usable: {err.errors()[0]['msg']}")
    cover = usable_cover(folder.cover) if folder.cover is not None else None  # art that is not an image is left out
    return Package(manifest, ext, folder.audio, lines, None, cover, None, song.word_lyrics(), song.melody())


@router.post("/api/v1/songs/ultrastar", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_host_or_key)])
async def import_ultrastar(
    store: Store,
    publisher: Pub,
    settings: Config,
    catalog: Cat,
    response: Response,
    archive: Annotated[UploadFile | None, File(description="a zip of an UltraStar song folder")] = None,
    txt: Annotated[UploadFile | None, File(description="the song's UltraStar .txt, with its audio")] = None,
    audio: Annotated[UploadFile | None, File(description="the song audio (mp3, flac, wav, m4a or ogg)")] = None,
    cover: Annotated[UploadFile | None, File(description="optional cover art (PNG, JPEG or WebP)")] = None,
    quality: Annotated[str | None, Form(description="separation option; the import default when left out")] = None,
    source_ref: Annotated[
        str | None,
        Form(pattern=SOURCE_REF_PATTERN, description="where the song came from; a second upload with it returns the first"),
    ] = None,
) -> IngestResponse:
    """
    Make a song from an UltraStar file and its audio: lyrics, word timing and notes from the file, stems separated.

    With ``source_ref``, a song already in the catalog is answered with 200 and ``existing: true``.
    """
    known = await existing_song(catalog, source_ref)
    if known is not None:
        response.status_code = status.HTTP_200_OK
        return known
    folder = await _folder(archive, txt, audio, cover, settings)
    package = await _package(folder, quality or settings.first_import_option, settings)
    ingested = await ingest_package(package, source_ref, store=store, publisher=publisher, settings=settings, catalog=catalog)
    if not ingested.created:
        response.status_code = status.HTTP_200_OK
    return ingested.response
