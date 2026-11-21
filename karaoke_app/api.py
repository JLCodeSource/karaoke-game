"""HTTP API of the karaoke game.

* ``POST /api/v1/songs``   ingest a song package (API key required)
* ``GET  /api/v1/songs``   list songs
* ``GET  /songs/{id}``     everything the player needs (lyrics, notes, audio urls)
* ``GET  /songs/{id}/status`` per-stage progress
* ``GET  /data/...``       the raw lyrics, melody and audio objects
"""

import json
import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile, status
from pydantic import ValidationError

from auth import require_api_key
from deps import get_publisher, get_store
from models import IngestResponse, MelodyEdit, MelodyNote, MelodyVersions, SongData, SongStatus, SongSummary
from publisher import Publisher
from ranged import ranged_response
from settings import Settings, get_settings
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.lyrics_event import LyricsEvent, LyricsEventStatus
from shared.schemas.song_package import (
    AUDIO_EXTENSIONS,
    SONG_ID_PATTERN,
    STEM_EXTENSION,
    LyricsError,
    SongManifest,
    audio_extension,
    parse_lyrics,
)
from status import compute_status
from store import SongStore

router = APIRouter()

Store = Annotated[SongStore, Depends(get_store)]
Pub = Annotated[Publisher, Depends(get_publisher)]
Config = Annotated[Settings, Depends(get_settings)]


async def _read_limited(upload: UploadFile, limit: int, name: str) -> bytes:
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"{name} is larger than the {limit // (1024 * 1024)} MB limit")
    if not data:
        raise HTTPException(422, f"{name} is empty")
    return data


def _song_id(song_id: str) -> str:
    """Song ids are UUIDs; anything else cannot name a song (and never reaches an object key)."""
    if not SONG_ID_PATTERN.match(song_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return song_id


@router.post("/api/v1/songs", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def ingest_song(
    manifest: Annotated[UploadFile, File(description="manifest.json")],
    audio: Annotated[UploadFile, File(description="the song audio (mp3, flac, wav, m4a or ogg)")],
    store: Store,
    publisher: Pub,
    settings: Config,
    lyrics: Annotated[UploadFile | None, File(description="lyrics.json: [{text, start, duration}]")] = None,
    vocals: Annotated[UploadFile | None, File(description="optional pre-made vocal stem (mp3)")] = None,
    accompaniment: Annotated[UploadFile | None, File(description="optional pre-made accompaniment stem (mp3)")] = None,
) -> IngestResponse:
    """Accept a song package: store it, then queue separation (or note extraction when stems are supplied)."""
    limit = settings.max_upload_bytes
    try:
        parsed_manifest = SongManifest.model_validate_json(await _read_limited(manifest, limit, "manifest"))
    except ValidationError as err:
        raise HTTPException(422, json.loads(err.json())) from err

    ext = audio_extension(audio.filename)
    if ext is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"audio must be one of {', '.join(AUDIO_EXTENSIONS)}")
    audio_bytes = await _read_limited(audio, limit, "audio")

    parsed_lyrics = None
    if lyrics is not None:
        try:
            parsed_lyrics = parse_lyrics(await _read_limited(lyrics, limit, "lyrics"))
        except LyricsError as err:
            raise HTTPException(422, str(err)) from err

    if (vocals is None) != (accompaniment is None):
        raise HTTPException(422, "supply both vocals and accompaniment, or neither")
    stems = None
    if vocals is not None and accompaniment is not None:
        if (
            audio_extension(vocals.filename, (STEM_EXTENSION,)) is None
            or audio_extension(accompaniment.filename, (STEM_EXTENSION,)) is None
        ):
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "stems must be mp3 files")
        stems = (await _read_limited(vocals, limit, "vocals"), await _read_limited(accompaniment, limit, "accompaniment"))

    song_id = str(uuid.uuid4())
    stored = await store.put_song(song_id, parsed_manifest, audio_bytes, ext, lyrics=parsed_lyrics, stems=stems)

    command_type = AudioProcessingCommandType.EXTRACT_MELODY if stems else AudioProcessingCommandType.SPLIT
    params: dict[str, str | float | int | bool] = {"source_key": stored.audio_key, "quality": parsed_manifest.quality}
    command = AudioProcessingCommand(song_id=song_id, command=command_type, params=params, request_id=f"req-{song_id}")
    try:
        await publisher.publish(settings.audio_commands_topic, command, key=song_id)
        if parsed_lyrics is not None:
            event = LyricsEvent(
                song_id=song_id,
                status=LyricsEventStatus.COMPLETE,
                language=parsed_manifest.language,
                request_id=command.request_id,
            )
            await publisher.publish(settings.lyrics_events_topic, event, key=song_id)
    except Exception as err:
        await store.delete_song(song_id)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Could not queue processing: {err}") from err

    return IngestResponse(song_id=song_id, status="queued", command=command_type.value, status_url=f"/songs/{song_id}/status")  # type: ignore[arg-type]


@router.get("/api/v1/songs")
async def list_songs(store: Store) -> list[SongSummary]:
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


@router.get("/songs/{song_id}")
async def get_song(song_id: str, store: Store) -> SongData:
    """Everything the player needs. 409 while the song is still being processed, 404 if it does not exist."""
    song = await store.get_song(_song_id(song_id))
    if song is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    edited = await store.get_edited_melody(song_id)
    notes = edited if edited is not None else await store.get_melody(song_id)
    if notes is None or not await store.has_accompaniment(song_id):
        raise HTTPException(status.HTTP_409_CONFLICT, "Song data not ready")
    return SongData(
        song_id=song_id,
        title=song.manifest.title,
        artist=song.manifest.artist,
        lyrics=await store.get_lyrics(song_id),
        melody_notes=[MelodyNote(**note) for note in notes],
        audio_url=f"/data/accompaniment/{song_id}",
        vocal_audio_url=f"/data/vocals/{song_id}" if await store.has_vocals(song_id) else None,
        melody_edited=edited is not None,
    )


async def _known_song(song_id: str, store: SongStore) -> str:
    if await store.get_song(_song_id(song_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Song not found")
    return song_id


@router.get("/api/v1/songs/{song_id}/melody")
async def get_melody_versions(song_id: str, store: Store) -> MelodyVersions:
    """The notes as extracted, and the corrected copy if there is one: what the melody check page edits."""
    await _known_song(song_id, store)
    original = await store.get_melody(song_id, edited=False)
    if original is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Song data not ready")
    edited = await store.get_edited_melody(song_id)
    return MelodyVersions(
        original=[MelodyNote(**n) for n in original], edited=None if edited is None else [MelodyNote(**n) for n in edited]
    )


@router.put("/api/v1/songs/{song_id}/melody", dependencies=[Depends(require_api_key)])
async def put_melody(song_id: str, body: MelodyEdit, store: Store) -> dict[str, int]:
    """Save corrected notes; the player uses them from now on. The extracted notes are kept."""
    await _known_song(song_id, store)
    notes = sorted((n.model_dump() for n in body.notes), key=lambda n: (n["start"], n["pitch"]))
    await store.put_edited_melody(song_id, notes)
    return {"notes": len(notes)}


@router.delete(
    "/api/v1/songs/{song_id}/melody", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)]
)
async def revert_melody(song_id: str, store: Store) -> Response:
    """Drop the corrections: the player goes back to the extracted notes."""
    await _known_song(song_id, store)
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


@router.get("/data/accompaniment/{song_id}")
async def get_accompaniment_file(song_id: str, request: Request, store: Store) -> Response:
    return ranged_response(request, await _fetch(song_id, store.get_accompaniment, "Accompaniment"), "audio/mpeg")


@router.get("/data/vocals/{song_id}")
async def get_vocals_file(song_id: str, request: Request, store: Store) -> Response:
    return ranged_response(request, await _fetch(song_id, store.get_vocals, "Vocals"), "audio/mpeg")
