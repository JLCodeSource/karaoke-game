"""HTTP API of the karaoke game.

* ``POST /api/v1/songs``   ingest a song package (API key required)
* ``GET  /api/v1/songs``   list songs
* ``GET  /songs/{id}``     everything the player needs (lyrics, notes, audio urls)
* ``GET  /songs/{id}/status`` per-stage progress
* ``GET  /songs/{id}/lyric-notes`` each timed word with the melody notes it overlaps
* ``GET  /data/...``       the raw lyrics, melody and audio objects
* ``GET  /api/v1/songs/{id}/stems`` the separation options a song has stems for, and the active one
* ``GET  /data/stems/{id}/{option}/{stem}`` one stem (drums, bass, ...) the option kept apart
* ``PUT  /api/v1/songs/{id}/stems/active`` choose the active option (API key required)
"""

import asyncio
import hashlib
import io
import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import Annotated, Literal

import httpx
import mutagen
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.mp4 import MP4
from mutagen.ogg import OggFileType
from mutagen.wave import WAVE
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.exc import IntegrityError

import processing
from auth import require_host, require_host_or_key
from catalog import MAX_PAGE_SIZE, Catalog, SongDoc, Sort, StoredFile
from cover_backfill import usable_cover
from deps import get_backfill_jobs, get_catalog, get_lookup_client, get_publisher, get_store
from error_handlers import refusal
from lookups import find_lyrics
from lyric_alignment import AlignError, align_song
from lyric_formats import LyricFormatError, file_word_timing, parse_lyrics_file
from lyrics_fetch import (
    BackfillSummary,
    LyricsOutcome,
    backfill_lyrics,
    fetch_in_background,
    fetch_lyrics,
    song_length,
    word_timed,
)
from lyrics_jobs import BackfillJob, BackfillJobs, BackfillRunning, JobState, Progress
from models import (
    ChooseStems,
    IngestResponse,
    MelodyEdit,
    MelodyNote,
    MelodyVersions,
    SongData,
    SongStatus,
    SongStatusName,
    SongSummary,
    StemOptions,
)
from publisher import Publisher
from ranged import ranged_response
from settings import Settings, get_settings
from shared.json_types import JSONObject
from shared.schemas.audio_command import AudioProcessingCommandType
from shared.schemas.lyric_alignment import WordTimedLyrics
from shared.schemas.lyrics_event import LyricsEvent, LyricsEventStatus
from shared.schemas.song_package import (
    AUDIO_EXTENSIONS,
    SONG_ID_PATTERN,
    STEM_EXTENSION,
    LyricItem,
    SeparationQuality,
    SongManifest,
    audio_extension,
)
from shared.separation_options import SUPPLIED_OPTION, option_names
from status import compute_status
from store import SongStore
from word_notes import LyricNotes, map_words_to_notes

router = APIRouter()

Store = Annotated[SongStore, Depends(get_store)]
Pub = Annotated[Publisher, Depends(get_publisher)]
Config = Annotated[Settings, Depends(get_settings)]
Cat = Annotated[Catalog | None, Depends(get_catalog)]
Lookup = Annotated[httpx.AsyncClient, Depends(get_lookup_client)]
Jobs = Annotated[BackfillJobs[BackfillSummary], Depends(get_backfill_jobs)]
SOURCE_REF_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9:._/-]{0,199}$"
QUEUE_FAILED = "Could not queue processing"  # said to the caller; the cause goes to the log


def check_size(size: int, limit: int, name: str) -> None:
    if size > limit:
        raise HTTPException(413, f"{name} is larger than the {limit:,} byte limit")


def audio_ext_or_415(filename: str | None) -> str:
    """The extension of an audio file the game accepts; HTTP 415 for any other."""
    ext = audio_extension(filename)
    if ext is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"audio must be one of {', '.join(AUDIO_EXTENSIONS)}")
    return ext


async def read_limited(upload: UploadFile, limit: int, name: str) -> bytes:
    data = await upload.read(limit + 1)
    check_size(len(data), limit, name)
    if not data:
        raise HTTPException(422, f"{name} is empty")
    return data


_CONTENT_TYPES: dict[str, type[mutagen.FileType]] = {
    ".mp3": MP3,
    ".flac": FLAC,
    ".wav": WAVE,
    ".m4a": MP4,
    ".ogg": OggFileType,
}


def _audio_length(data: bytes, ext: str) -> float | None:
    """The seconds of audio the header declares, or None if the bytes are not audio of the type ``ext`` names.

    Only the header is read; the rest is left to the decoders (a file cut short is a shorter song).
    """
    try:
        found = mutagen.File(io.BytesIO(data))
    except mutagen.MutagenError:
        return None
    if not isinstance(found, _CONTENT_TYPES[ext]):
        return None
    return float(getattr(found.info, "length", 0.0))


async def check_content(data: bytes, ext: str, name: str) -> None:
    length = await asyncio.to_thread(_audio_length, data, ext)
    if length is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"{name} is not readable {ext[1:]} audio")
    cap = get_settings().max_audio_seconds  # what the header may declare: decoders size their buffers from it
    if length > cap:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"{name} is longer than the {cap // 60} minute limit")


def _stored_file(key: str, data: bytes) -> StoredFile:
    return StoredFile(key=key, sha256=hashlib.sha256(data).hexdigest(), size=len(data))


def existing_response(song_id: object, song_status: SongStatusName) -> IngestResponse:
    return IngestResponse(
        song_id=str(song_id),
        status=song_status,
        command=None,
        status_url=f"/songs/{song_id}/status",
        existing=True,
    )


async def existing_song(catalog: Catalog | None, source_ref: str | None) -> IngestResponse | None:
    """The answer for a song the catalog already holds under ``source_ref``, or None."""
    known = await catalog.get_by_source_ref(source_ref) if catalog is not None and source_ref else None
    return existing_response(known.song_id, known.status) if known is not None else None


def _song_id(song_id: str) -> str:
    """Song ids are UUIDs; anything else cannot name a song (and never reaches an object key)."""
    if not SONG_ID_PATTERN.fullmatch(song_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return song_id


@dataclass(frozen=True)
class Package:
    manifest: SongManifest
    ext: str
    audio: bytes
    lyrics: list[LyricItem] | None
    stems: tuple[bytes, bytes] | None
    cover: bytes | None = None  # a PNG, JPEG or WebP image: set when the song is imported from the music folder
    plain_lyrics: list[str] | None = None  # untimed lines, when there are no timed ones (an import)
    word_lyrics: WordTimedLyrics | None = None  # word timing from a lyrics file or an UltraStar import
    melody: list[MelodyNote] | None = None  # notes that came with the song: no pitch detection (an UltraStar import)


async def _read_stems(vocals: UploadFile | None, accompaniment: UploadFile | None, limit: int) -> tuple[bytes, bytes] | None:
    """The supplied vocal and accompaniment stems, checked; None when neither was sent."""
    if (vocals is None) != (accompaniment is None):
        raise HTTPException(422, "supply both vocals and accompaniment, or neither")
    if vocals is None or accompaniment is None:
        return None
    if (
        audio_extension(vocals.filename, (STEM_EXTENSION,)) is None
        or audio_extension(accompaniment.filename, (STEM_EXTENSION,)) is None
    ):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "stems must be mp3 files")
    stems = (await read_limited(vocals, limit, "vocals"), await read_limited(accompaniment, limit, "accompaniment"))
    for name, data in zip(("vocals", "accompaniment"), stems, strict=True):
        await check_content(data, STEM_EXTENSION, name)
    return stems


async def _read_package(
    manifest: UploadFile,
    audio: UploadFile,
    lyrics: UploadFile | None,
    vocals: UploadFile | None,
    accompaniment: UploadFile | None,
    cover: UploadFile | None,
    settings: Settings,
) -> Package:
    """Read and check every part of an upload; HTTP errors for anything wrong."""
    try:
        parsed_manifest = SongManifest.model_validate_json(
            await read_limited(manifest, settings.max_manifest_bytes, "manifest")
        )
    except ValidationError as err:
        raise HTTPException(422, json.loads(err.json())) from err

    ext = audio_ext_or_415(audio.filename)
    audio_bytes = await read_limited(audio, settings.max_upload_bytes, "audio")
    await check_content(audio_bytes, ext, "audio")

    parsed_lyrics = word_lyrics = None
    if lyrics is not None:
        try:
            read = parse_lyrics_file(lyrics.filename, await read_limited(lyrics, settings.max_lyrics_bytes, "lyrics"))
        except LyricFormatError as err:
            raise refusal(422, f"The lyrics could not be read: {err}", err, "song upload lyrics") from err
        parsed_lyrics = list(read.lines)
        word_lyrics = file_word_timing(read)

    stems = await _read_stems(vocals, accompaniment, settings.max_upload_bytes)
    cover_bytes = None
    if cover is not None:
        cover_bytes = usable_cover(await read_limited(cover, settings.max_cover_bytes, "cover"))
        if cover_bytes is None:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "cover must be a PNG, JPEG or WebP image")
    return Package(parsed_manifest, ext, audio_bytes, parsed_lyrics, stems, cover_bytes, word_lyrics=word_lyrics)


async def _record(
    catalog: Catalog, store: SongStore, song_id: str, audio_key: str, package: Package, source_ref: str | None
) -> tuple[str, SongStatusName] | None:
    """
    Add the stored song to the catalog with its files' hashes.

    Returns None normally. If another upload with the same source_ref got there first, this song's objects are
    removed and the other song's (id, status) is returned instead.
    """
    files = {"source": _stored_file(audio_key, package.audio)}
    if package.stems is not None:
        files["vocals"] = _stored_file(store.vocals_key(song_id, SUPPLIED_OPTION), package.stems[0])
        files["accompaniment"] = _stored_file(store.accompaniment_key(song_id, SUPPLIED_OPTION), package.stems[1])
    m = package.manifest
    doc = SongDoc(
        title=m.title,
        artist=m.artist,
        language=m.language,
        duration=m.duration,
        notes=m.notes,
        has_lyrics=package.lyrics is not None or bool(package.plain_lyrics),
        has_cover=package.cover is not None,
        files=files,
        processing=processing.versions(
            m.quality, stems_supplied=package.stems is not None, melody_supplied=package.melody is not None
        ),
    )
    try:
        await catalog.add(song_id, doc, source_ref=source_ref)
    except IntegrityError:
        await store.delete_song(song_id)
        known = await catalog.get_by_source_ref(source_ref) if source_ref else None
        if known is None:
            raise
        return str(known.song_id), known.status
    return None


@router.post("/api/v1/songs", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_host_or_key)])
async def ingest_song(
    manifest: Annotated[UploadFile, File(description="manifest.json")],
    audio: Annotated[UploadFile, File(description="the song audio (mp3, flac, wav, m4a or ogg)")],
    store: Store,
    publisher: Pub,
    settings: Config,
    catalog: Cat,
    response: Response,
    background: BackgroundTasks,
    client: Lookup,
    lyrics: Annotated[UploadFile | None, File(description="lyrics.json: [{text, start, duration}]")] = None,
    vocals: Annotated[UploadFile | None, File(description="optional pre-made vocal stem (mp3)")] = None,
    accompaniment: Annotated[UploadFile | None, File(description="optional pre-made accompaniment stem (mp3)")] = None,
    cover: Annotated[UploadFile | None, File(description="optional cover art (PNG, JPEG or WebP)")] = None,
    source_ref: Annotated[
        str | None,
        Form(pattern=SOURCE_REF_PATTERN, description="where the song came from; a second upload with it returns the first"),
    ] = None,
) -> IngestResponse:
    """
    Accept a song package: store it, then queue separation (or note extraction when stems are supplied).

    With ``source_ref``, a song that is already in the catalog is not stored again: the answer is 200 with that
    song's id and ``existing: true``.
    """
    known = await existing_song(catalog, source_ref)
    if known is not None:
        response.status_code = status.HTTP_200_OK
        return known
    package = await _read_package(manifest, audio, lyrics, vocals, accompaniment, cover, settings)
    ingested = await ingest_package(
        package, source_ref, store=store, publisher=publisher, settings=settings, catalog=catalog, lookup=(background, client)
    )
    if not ingested.created:  # the same source_ref arrived twice at once: the first one won
        response.status_code = status.HTTP_200_OK
    return ingested.response


@dataclass(frozen=True)
class Ingested:
    response: IngestResponse
    created: bool  # False when the song was already in the catalog (same source_ref)


async def _store_extras(store: SongStore, song_id: str, package: Package) -> None:
    """Store what a package carries beyond the song itself: cover art, untimed lyrics, word timing and notes."""
    if package.cover is not None:
        await store.put_cover(song_id, package.cover)
    if package.plain_lyrics:
        await store.put_plain_lyrics(song_id, package.plain_lyrics)
    if package.word_lyrics is not None:
        await store.put_word_lyrics(song_id, package.word_lyrics)
    if package.melody is not None:
        await store.put_melody(song_id, [note.model_dump() for note in package.melody])


async def ingest_package(
    package: Package,
    source_ref: str | None,
    *,
    store: SongStore,
    publisher: Publisher,
    settings: Settings,
    catalog: Catalog | None,
    lookup: tuple[BackgroundTasks, httpx.AsyncClient] | None = None,
) -> Ingested:
    """
    Store a checked package, record it in the catalog and queue its processing: what both an upload and an import do.

    ``lookup`` (the response's background tasks and a client) asks LRCLIB for lyrics after answering when the package
    has none. HTTP 503 if processing cannot be queued; nothing is kept then.
    """
    parsed_manifest, parsed_lyrics, stems = package.manifest, package.lyrics, package.stems
    song_id = str(uuid.uuid4())
    stored = await store.put_song(song_id, parsed_manifest, package.audio, package.ext, lyrics=parsed_lyrics, stems=stems)
    await _store_extras(store, song_id, package)
    if catalog is not None:
        known_id = await _record(catalog, store, song_id, stored.audio_key, package, source_ref)
        if known_id is not None:
            return Ingested(existing_response(*known_id), created=False)

    try:
        command_type = await processing.queue(
            publisher,
            settings,
            song_id,
            stored.audio_key,
            quality=parsed_manifest.quality,
            stems_supplied=stems is not None,
            active_option=stored.active_option,
            skip_melody=package.melody is not None,
        )
        if parsed_lyrics is not None:
            event = LyricsEvent(
                song_id=song_id,
                status=LyricsEventStatus.COMPLETE,
                language=parsed_manifest.language,
                request_id=f"req-{song_id}",
            )
            await publisher.publish(settings.lyrics_events_topic, event, key=song_id)
    except Exception as err:
        await store.delete_song(song_id)
        if catalog is not None:
            await catalog.delete(song_id)
        raise refusal(status.HTTP_503_SERVICE_UNAVAILABLE, QUEUE_FAILED, err, f"song upload {song_id}") from err

    if parsed_lyrics is None and settings.enrich_online and lookup is not None:  # look the song up on LRCLIB after answering
        background, client = lookup
        background.add_task(fetch_in_background, store, catalog, client, song_id)

    command: Literal["split", "extract_melody"] = (
        "split" if command_type is AudioProcessingCommandType.SPLIT else "extract_melody"
    )
    return Ingested(
        IngestResponse(song_id=song_id, status="queued", command=command, status_url=f"/songs/{song_id}/status"), created=True
    )


@router.get("/api/v1/songs")
async def list_songs(
    store: Store,
    catalog: Cat,
    response: Response,
    q: Annotated[str | None, Query(max_length=200, description="text in the title or artist")] = None,
    artist: Annotated[str | None, Query(max_length=200)] = None,
    title: Annotated[str | None, Query(max_length=200)] = None,
    song_status: Annotated[SongStatusName | None, Query(alias="status")] = None,
    source_ref: Annotated[str | None, Query(pattern=SOURCE_REF_PATTERN)] = None,
    sort: Annotated[Sort, Query()] = "newest",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = MAX_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SongSummary]:
    """
    Songs, newest first. With the catalog, filters, sorting and paging apply and ``X-Total-Count`` says how many
    match in all; without it (no database), every stored song is listed and the filters are ignored.
    """
    if catalog is not None:
        rows, total = await catalog.search(
            q=q,
            artist=artist,
            title=title,
            status=song_status,
            source_ref=source_ref,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        response.headers["X-Total-Count"] = str(total)
        return [
            SongSummary(
                song_id=str(row.song_id),
                title=row.doc.title,
                artist=row.doc.artist,
                created_at=row.created_at.timestamp(),
                status=row.status,
                source_ref=row.source_ref,
                has_lyrics=row.doc.has_lyrics,
                has_cover=row.doc.has_cover,
                difficulty=row.doc.difficulty,
            )
            for row in rows
        ]
    summaries = []
    for song in await store.list_songs():
        current = await compute_status(store, song.song_id)
        summaries.append(
            SongSummary(
                song_id=song.song_id,
                title=song.manifest.title,
                artist=song.manifest.artist,
                created_at=song.created_at,
                status=current.status if current else "queued",
            )
        )
    return summaries


@router.get("/songs/{song_id}/status")
async def get_song_status(song_id: str, store: Store) -> SongStatus:
    current = await compute_status(store, _song_id(song_id))
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return current


@dataclass(frozen=True)
class SungLyrics:
    """The lyrics the player gets: lines, untimed lines, word times, and where they came from."""

    lines: list[LyricItem]
    plain: list[str]
    words: list[LyricItem] | None
    aligned: bool  # the word times are an alignment to the vocal stem
    edited: bool  # the lines are a host's correction


async def _sung_lyrics(store: SongStore, song_id: str, *, aligned: bool) -> SungLyrics:
    """A host's corrected lines first (word timing made for the old text is dropped); else the alignment, LRCLIB's
    word timing (unless ``aligned`` is False), the stored lines, or the untimed lines, in that order."""
    corrected = await store.get_edited_lyrics(song_id)
    if corrected is not None:
        return SungLyrics(lines=corrected, plain=[], words=None, aligned=False, edited=True)
    alignment = await store.get_aligned_lyrics(song_id) if aligned else None
    timed = alignment or (await store.get_word_lyrics(song_id) if aligned else None)
    if timed is not None:
        words = timed.word_items()
        return SungLyrics(lines=timed.line_items(), plain=[], words=words, aligned=alignment is not None, edited=False)
    lines = await store.get_lyrics(song_id)
    plain = [] if lines else await store.get_plain_lyrics(song_id)
    return SungLyrics(lines=lines, plain=plain, words=None, aligned=False, edited=False)


@router.get("/songs/{song_id}")
async def get_song(
    song_id: str,
    store: Store,
    catalog: Cat,
    *,
    aligned: Annotated[bool, Query(description="use the aligned lyrics when there are any")] = True,
) -> SongData:
    """Everything the player needs. 409 while the song is still being processed, 404 if it does not exist."""
    song = await store.get_song(_song_id(song_id))
    if song is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    edited = await store.get_edited_melody(song_id)
    notes = edited if edited is not None else await store.get_melody(song_id)
    if notes is None or not await store.has_accompaniment(song_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Song data not ready")
    sung = await _sung_lyrics(store, song_id, aligned=aligned)
    doc = await _catalog_doc(catalog, song_id)
    lookup = _lyrics_lookup_of(doc)
    return SongData(
        song_id=song_id,
        title=song.manifest.title,
        artist=song.manifest.artist,
        lyrics=sung.lines,
        plain_lyrics=sung.plain,
        lyrics_status=str(lookup["status"]) if lookup and lookup.get("status") else None,
        lyrics_reason=str(lookup["reason"]) if lookup and lookup.get("reason") else None,
        lyrics_aligned=sung.aligned,
        lyric_words=sung.words,
        melody_notes=[MelodyNote(**note) for note in notes],
        audio_url=f"/data/accompaniment/{song_id}",
        vocal_audio_url=f"/data/vocals/{song_id}" if await store.has_vocals(song_id) else None,
        melody_edited=edited is not None,
        lyrics_edited=sung.edited,
        lyric_offset=doc.lyric_offset if doc is not None else 0.0,
        cover_url=f"/api/v1/songs/{song_id}/cover" if doc is not None and doc.has_cover else None,
    )


@router.get("/songs/{song_id}/lyric-notes")
async def get_lyric_notes(song_id: str, store: Store, catalog: Cat) -> LyricNotes:
    """Each timed word with the melody notes it overlaps and a syllable per note (derived, never stored)."""
    await known_song(song_id, store)
    aligned = await store.get_aligned_lyrics(song_id)
    given = None if aligned else await store.get_word_lyrics(song_id)
    timed = aligned or given
    if timed is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Song has no word timing yet")
    notes = await store.get_melody(song_id)
    if notes is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Song has no notes yet")
    words = map_words_to_notes(timed, [MelodyNote(**note) for note in notes], await _lyric_offset(catalog, song_id))
    source: Literal["aligned", "lrclib", "file", "ultrastar"] = "aligned"
    if given is not None:
        source = "file" if given.source == "file" else "ultrastar" if given.source == "ultrastar" else "lrclib"
    return LyricNotes(song_id=song_id, source=source, words=words)


async def _catalog_doc(catalog: Catalog | None, song_id: str) -> SongDoc | None:
    """The song's catalog document, or None when there is no catalog or no row."""
    known = await catalog.get(song_id) if catalog is not None else None
    return known.doc if known is not None else None


def _lyrics_lookup_of(doc: SongDoc | None) -> JSONObject | None:
    """What the last LRCLIB lookup for the song recorded on its catalog document."""
    lookup = (doc.model_extra or {}).get("lyrics_lookup") if doc is not None else None
    return lookup if isinstance(lookup, dict) else None


async def _lyric_offset(catalog: Catalog | None, song_id: str) -> float:
    doc = await _catalog_doc(catalog, song_id)
    return doc.lyric_offset if doc is not None else 0.0


class AlignmentSummary(BaseModel):
    offset: float
    confidence: float
    lines: int


@router.post("/api/v1/songs/{song_id}/align-lyrics", dependencies=[Depends(require_host)])
async def align_lyrics(song_id: str, store: Store) -> AlignmentSummary:
    """Align the lyrics to the vocal stem and store the result beside them (the original lyrics are kept)."""
    await known_song(song_id, store)
    try:
        result = await align_song(store, song_id)
    except AlignError as err:
        raise refusal(
            status.HTTP_409_CONFLICT, "The lyrics could not be aligned to the vocal stem", err, f"align of {song_id}"
        ) from err
    return AlignmentSummary(offset=result.offset, confidence=result.confidence, lines=len(result.lines))


@router.delete(
    "/api/v1/songs/{song_id}/align-lyrics", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)]
)
async def discard_alignment(song_id: str, store: Store) -> None:
    """Drop the alignment; the song's original lyrics are used again."""
    await store.delete_aligned_lyrics(_song_id(song_id))


def _require_online(settings: Settings) -> None:
    if not settings.enrich_online:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online lookups are switched off (ENRICH_ONLINE=0)")


class WordTimingSummary(BaseModel):
    record_id: int | None
    fit: str
    lines: int
    words: int


@router.post("/api/v1/songs/{song_id}/lrclib-words", dependencies=[Depends(require_host)])
async def fetch_word_timing(
    song_id: str, store: Store, catalog: Cat, settings: Annotated[Settings, Depends(get_settings)], client: Lookup
) -> WordTimingSummary:
    """Look the song up on LRCLIB and, if it has word timing, store that beside the lyrics (the original is kept)."""
    song_id = _song_id(song_id)
    song = await store.get_song(song_id)
    if song is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    _require_online(settings)
    length = await song_length(catalog, song_id, song.manifest.duration)
    found = await find_lyrics(client, song.manifest.artist, song.manifest.title, length)
    if found is None or not found.word_lines:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "LRCLIB has no word-timed lyrics for this song")
    timed = word_timed(found)
    await store.put_word_lyrics(song_id, timed)
    return WordTimingSummary(record_id=found.record_id, fit=found.fit, lines=len(timed.lines), words=len(timed.word_items()))


class BackfillStatus(BaseModel):
    job_id: str
    state: JobState
    total: int
    processed: int
    found: int
    not_found: int
    plain_only: int
    skipped: int
    aligned: int
    failed: int
    error: str | None = None

    @classmethod
    def of(cls, job: BackfillJob[BackfillSummary]) -> "BackfillStatus":
        return cls(
            job_id=job.job_id, state=job.state, total=job.total, processed=job.processed, error=job.error, **asdict(job.counts)
        )


@router.post(
    "/api/v1/lyrics/backfill",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=BackfillStatus,
    dependencies=[Depends(require_host)],
    responses={409: {"description": "a backfill is already running; its job_id is in the body"}},
)
async def backfill_all_lyrics(
    store: Store,
    catalog: Cat,
    settings: Config,
    client: Lookup,
    jobs: Jobs,
    response: Response,
    *,
    retry_missing: Annotated[bool, Query(description="ask again about songs LRCLIB had nothing for")] = False,
) -> BackfillStatus | JSONResponse:
    """Start looking up lyrics for every catalog song that has none, and return the job at once (poll its status)."""
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    _require_online(settings)

    def work(progress: Progress[BackfillSummary]) -> Awaitable[BackfillSummary]:
        return backfill_lyrics(store, catalog, client, retry_missing=retry_missing, on_progress=progress)

    try:
        job = jobs.start(work)
    except BackfillRunning as running:
        return JSONResponse(
            {"detail": "a lyrics backfill is already running", **BackfillStatus.of(running.job).model_dump()},
            status_code=status.HTTP_409_CONFLICT,
        )
    response.headers["Location"] = f"/api/v1/lyrics/backfill/{job.job_id}"
    return BackfillStatus.of(job)


@router.get("/api/v1/lyrics/backfill/{job_id}", dependencies=[Depends(require_host)])
async def backfill_status(job_id: str, jobs: Jobs) -> BackfillStatus:
    """How far a lyrics backfill has got (state, songs done of the total, and the counts so far or at the end)."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such lyrics backfill job")
    return BackfillStatus.of(job)


@router.post("/api/v1/songs/{song_id}/lyrics", dependencies=[Depends(require_host)])
async def fetch_song_lyrics(song_id: str, store: Store, catalog: Cat, settings: Config, client: Lookup) -> LyricsOutcome:
    """Look the song up on LRCLIB if it has no lyrics yet (safe to repeat: a song with lyrics is left alone)."""
    song_id = _song_id(song_id)
    _require_online(settings)
    try:
        return await fetch_lyrics(store, catalog, client, song_id)
    except processing.NotFoundError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err


@router.delete(
    "/api/v1/songs/{song_id}/lrclib-words", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)]
)
async def discard_word_timing(song_id: str, store: Store) -> None:
    await store.delete_word_lyrics(_song_id(song_id))


MAX_LYRIC_OFFSET = 30.0


class LyricOffset(BaseModel):
    seconds: float = Field(ge=-MAX_LYRIC_OFFSET, le=MAX_LYRIC_OFFSET)


@router.put("/api/v1/songs/{song_id}/lyric-offset", dependencies=[Depends(require_host)])
async def set_lyric_offset(song_id: str, body: LyricOffset, catalog: Cat) -> LyricOffset:
    """Store how many seconds to shift a song's lyrics by (positive: later). Needs the catalog."""
    song_id = _song_id(song_id)
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    if await catalog.update_doc(song_id, lyric_offset=round(body.seconds, 3)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return LyricOffset(seconds=round(body.seconds, 3))


async def known_song(song_id: str, store: SongStore) -> str:
    """``song_id`` when it names a stored song; any other id is a 404 (and never reaches an object key)."""
    if await store.get_song(_song_id(song_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return song_id


@router.get("/api/v1/songs/{song_id}/melody")
async def get_melody_versions(song_id: str, store: Store) -> MelodyVersions:
    """The notes as extracted, and the corrected copy if there is one: what the melody check page edits."""
    await known_song(song_id, store)
    original = await store.get_melody(song_id, edited=False)
    if original is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Song data not ready")
    edited = await store.get_edited_melody(song_id)
    return MelodyVersions(
        original=[MelodyNote(**n) for n in original], edited=None if edited is None else [MelodyNote(**n) for n in edited]
    )


@router.put("/api/v1/songs/{song_id}/melody", dependencies=[Depends(require_host)])
async def put_melody(song_id: str, body: MelodyEdit, store: Store) -> dict[str, int]:
    """Save corrected notes; the player uses them from now on. The extracted notes are kept."""
    await known_song(song_id, store)
    notes = sorted((n.model_dump() for n in body.notes), key=lambda n: (n["start"], n["pitch"]))
    await store.put_edited_melody(song_id, notes)
    return {"notes": len(notes)}


@router.delete("/api/v1/songs/{song_id}/melody", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)])
async def revert_melody(song_id: str, store: Store) -> Response:
    """Drop the corrections: the player goes back to the extracted notes."""
    await known_song(song_id, store)
    await store.delete_edited_melody(song_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _fetch(song_id: str, read: Callable[[str], Awaitable[bytes]], what: str) -> bytes:
    try:
        return await read(_song_id(song_id))
    except HTTPException:
        raise
    except Exception as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found") from err


@router.get("/data/lyrics/{song_id}")
async def get_lyrics_file(song_id: str, store: Store) -> Response:
    return Response(content=await _fetch(song_id, store.get_lyrics_bytes, "Lyrics"), media_type="application/json")


@router.get("/data/melody/{song_id}")
async def get_melody_file(song_id: str, store: Store) -> Response:
    return Response(content=await _fetch(song_id, store.get_melody_bytes, "Melody"), media_type="application/json")


def _stems_of(option: str | None, read: Callable[[str, str | None], Awaitable[bytes]]) -> Callable[[str], Awaitable[bytes]]:
    """A reader of the stems of ``option`` (the active option when None); an option nobody has is not found."""
    if option is not None and option not in (*option_names(), SUPPLIED_OPTION):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Stems not found")

    async def read_stems(song_id: str) -> bytes:
        return await read(song_id, option)

    return read_stems


OptionQuery = Annotated[str | None, Query(description="a separation option's stems instead of the active ones")]


@router.get("/data/accompaniment/{song_id}")
async def get_accompaniment_file(song_id: str, request: Request, store: Store, option: OptionQuery = None) -> Response:
    reader = _stems_of(option, store.get_accompaniment)
    return ranged_response(request, await _fetch(song_id, reader, "Accompaniment"), "audio/mpeg")


@router.get("/data/vocals/{song_id}")
async def get_vocals_file(song_id: str, request: Request, store: Store, option: OptionQuery = None) -> Response:
    return ranged_response(request, await _fetch(song_id, _stems_of(option, store.get_vocals), "Vocals"), "audio/mpeg")


@router.get("/data/stems/{song_id}/{option}/{stem}")
async def get_kept_stem_file(song_id: str, option: str, stem: str, request: Request, store: Store) -> Response:
    """One stem (drums, bass, ...) that a separation option kept beside its accompaniment."""

    async def read(sid: str) -> bytes:
        return await store.get_kept_stem(sid, option, stem)

    return ranged_response(request, await _fetch(song_id, read, "Stem"), "audio/mpeg")


@router.get("/api/v1/songs/{song_id}/stems")
async def get_stem_options(song_id: str, store: Store) -> StemOptions:
    """Which separation options the song has stems for, and which one is active."""
    stored = await store.get_song(_song_id(song_id))
    if stored is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return StemOptions(
        active=stored.active_option, options=await store.stem_options(song_id), stems=await store.kept_stems_by_option(song_id)
    )


@router.put(
    "/api/v1/songs/{song_id}/stems/active", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_host_or_key)]
)
async def choose_stems(
    song_id: str, body: ChooseStems, store: Store, publisher: Pub, settings: Config, catalog: Cat
) -> IngestResponse:
    """Play another option's stems (one the song was separated with) and make the notes again from its vocals."""
    song_id = _song_id(song_id)
    try:
        await processing.activate(song_id, body.option, store, publisher, settings, catalog)
    except processing.NotFoundError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    except processing.NoStemsError as err:
        raise refusal(
            status.HTTP_409_CONFLICT, "The song has no stems made with that option", err, f"stems choice of {song_id}"
        ) from err
    except Exception as err:  # the broker is away
        raise refusal(status.HTTP_503_SERVICE_UNAVAILABLE, QUEUE_FAILED, err, f"stems choice of {song_id}") from err
    return IngestResponse(song_id=song_id, status="queued", command="extract_melody", status_url=f"/songs/{song_id}/status")


class ReprocessRequest(BaseModel):
    quality: SeparationQuality | None = None  # default: the quality the song was uploaded with
    melody_only: bool = False  # keep the stems, redo the notes


@router.post(
    "/api/v1/songs/{song_id}/reprocess", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(require_host_or_key)]
)
async def reprocess_song(
    song_id: str, store: Store, publisher: Pub, settings: Config, catalog: Cat, body: ReprocessRequest | None = None
) -> IngestResponse:
    """Throw away a song's stems and notes and make them again from its original."""
    song_id = _song_id(song_id)
    request = body or ReprocessRequest()
    try:
        done = await processing.reprocess(
            song_id, store, publisher, settings, catalog, quality=request.quality, melody_only=request.melody_only
        )
    except processing.NotFoundError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found") from err
    except Exception as err:  # the broker is away: nothing was queued
        raise refusal(status.HTTP_503_SERVICE_UNAVAILABLE, QUEUE_FAILED, err, f"reprocess of {song_id}") from err
    return IngestResponse(
        song_id=song_id,
        status="queued",
        command="split" if done.command is AudioProcessingCommandType.SPLIT else "extract_melody",
        status_url=f"/songs/{song_id}/status",
    )


@router.post("/api/v1/reprocess", dependencies=[Depends(require_host_or_key)])
async def reprocess_outdated(store: Store, publisher: Pub, settings: Config, catalog: Cat) -> dict[str, list[str]]:
    """Process again every song made by an older separation or melody version (needs the catalog)."""
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    done = await processing.reprocess_outdated(store, publisher, settings, catalog)
    return {"queued": [item.song_id for item in done]}


@router.delete("/api/v1/songs/{song_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)])
async def delete_song(song_id: str, store: Store, catalog: Cat) -> Response:
    """Delete a song: its original, lyrics, stems, notes and catalog entry."""
    song_id = _song_id(song_id)
    if await store.get_song(song_id) is None and (catalog is None or await catalog.get(song_id) is None):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    await store.delete_song(song_id)
    if catalog is not None:
        await catalog.delete(song_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
