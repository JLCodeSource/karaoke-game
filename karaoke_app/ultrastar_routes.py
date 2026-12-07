"""Upload of an UltraStar song: ``POST /api/v1/songs/ultrastar``.

Send the song's ``.txt`` with its ``audio`` (and optionally a ``cover``), or an ``archive``: a zip of an UltraStar song
folder. The lyrics, their word timing and the notes come from the file, so the song skips pitch detection and
alignment; it is still separated into stems for its backing track. The zip is read in memory, member by member and
within limits: nothing in it is ever written to a path.

``GET /api/v1/songs/{song_id}/ultrastar`` goes the other way: a host downloads a song as such a zip (the song file, its
audio and its cover). The zip is written as it is sent, to no file.
"""

import asyncio
import io
import re
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from api import (
    SOURCE_REF_PATTERN,
    Cat,
    Config,
    Package,
    Pub,
    Store,
    audio_ext_or_415,
    check_content,
    existing_song,
    ingest_package,
    known_song,
    read_limited,
)
from auth import require_host, require_host_or_key
from catalog import Catalog
from cover_backfill import usable_cover
from models import IngestResponse, MelodyNote
from rate_limit import limited
from settings import Settings
from shared.schemas.lyric_alignment import TimedLyrics
from shared.schemas.song_package import AUDIO_EXTENSIONS, SongManifest, StoredSong
from store import SongStore
from ultrastar import UltraStarError, UltraStarSong, export_ultrastar, parse_ultrastar, timed_from_lines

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
        return await asyncio.to_thread(unpack, await read_limited(archive, settings.max_upload_bytes, "archive"), settings)
    if txt is None or audio is None:
        _refuse("send an archive, or a txt together with its audio")
    return Folder(
        txt=await read_limited(txt, settings.max_lyrics_bytes, "txt"),
        audio=await read_limited(audio, settings.max_upload_bytes, "audio"),
        audio_name=audio.filename or "",
        cover=await read_limited(cover, settings.max_cover_bytes, "cover") if cover is not None else None,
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


# export ---------------------------------------------------------------------------------------------------------------
CHUNK = 256 * 1024  # what the zip is written and sent in
_UNSAFE = re.compile(r"[^A-Za-z0-9 ()'&,+_-]+")
_COVER_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
export_limit = limited("exports", lambda settings: settings.rate_limit_exports)


def file_stem(artist: str | None, title: str) -> str:
    """A name for the song's files that is safe anywhere: plain ASCII letters, digits and a few marks, never a path."""
    safe = _UNSAFE.sub("_", f"{artist} - {title}" if artist else title)
    safe = re.sub(r"[ _]{2,}", " ", safe).strip(" _-")[:100].strip(" _-")
    return safe if re.search(r"[A-Za-z0-9]", safe) else "song"


class _Sink(io.RawIOBase):
    """Where the zip is written: not seekable (so entries get data descriptors), and emptied after each chunk."""

    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._written = 0

    def writable(self) -> bool:
        return True

    def write(self, data: bytes | bytearray | memoryview) -> int:  # type: ignore[override]
        self._chunks.append(bytes(data))
        self._written += len(data)
        return len(data)

    def tell(self) -> int:
        return self._written

    def drain(self) -> bytes:
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def zip_stream(files: list[tuple[str, bytes, int]]) -> Iterator[bytes]:
    """A zip of ``(name, data, compression)`` files, in chunks as it is written; nothing goes to disk."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w") as archive:
        for name, data, compression in files:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = compression
            with archive.open(info, "w") as member:
                for start in range(0, len(data), CHUNK):
                    member.write(data[start : start + CHUNK])
                    if chunk := sink.drain():
                        yield chunk
    if tail := sink.drain():
        yield tail


async def _timed_lyrics(store: SongStore, song_id: str) -> TimedLyrics | None:
    """The lyrics with word times as the player sings them: a host's corrected lines, else the alignment, LRCLIB's or the
    file's word timing, else the stored lines (their words spread over each line). None when the song has no timed lyrics."""
    if (corrected := await store.get_edited_lyrics(song_id)) is not None:
        return timed_from_lines(corrected)
    timed = await store.get_aligned_lyrics(song_id) or await store.get_word_lyrics(song_id)
    if timed is not None:
        return timed
    lines = await store.get_lyrics(song_id)
    return timed_from_lines(lines) if lines else None


async def _export_files(store: SongStore, catalog: Catalog | None, song: StoredSong) -> list[tuple[str, bytes, int]]:
    """The zip's members (name, data, compression): the song file, the audio, and the cover when there is one."""
    timed = await _timed_lyrics(store, song.song_id)
    melody = await store.get_melody(song.song_id)
    if timed is None or melody is None:
        _refuse("The song has no lyrics or no notes to export yet", status.HTTP_409_CONFLICT)
    known = await catalog.get(song.song_id) if catalog is not None else None
    audio = await store.storage.get_object(store.settings.source_bucket, song.audio_key)
    art = await store.get_cover(song.song_id)
    stem = file_stem(song.manifest.artist, song.manifest.title)
    audio_name = stem + PurePosixPath(song.audio_key).suffix.lower()
    cover_name = stem + _COVER_EXTENSIONS[art[1]] if art else None
    txt = export_ultrastar(
        title=song.manifest.title,
        artist=song.manifest.artist,
        audio=audio_name,
        cover=cover_name,
        lyrics=timed,
        notes=[MelodyNote(**note) for note in melody],
        offset=known.doc.lyric_offset if known is not None else 0.0,
    )
    files = [(stem + ".txt", txt.encode(), zipfile.ZIP_DEFLATED), (audio_name, audio, zipfile.ZIP_STORED)]
    if art and cover_name:
        files.append((cover_name, art[0], zipfile.ZIP_STORED))
    return files


@router.get(
    "/api/v1/songs/{song_id}/ultrastar",
    dependencies=[Depends(require_host), *export_limit],
    response_class=StreamingResponse,
    responses={200: {"content": {"application/zip": {}}, "description": "the song as an UltraStar folder, zipped"}},
)
async def export_ultrastar_zip(song_id: str, store: Store, catalog: Cat) -> StreamingResponse:
    """The song as an UltraStar (format 1.0.0) zip: its ``.txt`` with notes and word timing, its audio and its cover."""
    await known_song(song_id, store)
    song = await store.get_song(song_id)
    if song is None:  # removed since the check above
        _refuse("Song not found", status.HTTP_404_NOT_FOUND)
    files = await _export_files(store, catalog, song)
    stem = file_stem(song.manifest.artist, song.manifest.title)
    return StreamingResponse(
        zip_stream(files), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{stem}.zip"'}
    )
