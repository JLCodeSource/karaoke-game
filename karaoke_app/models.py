"""Response models of the karaoke_app API. The song package itself is defined in shared/schemas/song_package.py."""

from typing import Literal

from pydantic import BaseModel

from shared.schemas.song_package import LyricItem

StageState = Literal["none", "pending", "processing", "complete", "error"]


class MelodyNote(BaseModel):
    pitch: int  # MIDI pitch
    start: float
    duration: float


class SongData(BaseModel):
    song_id: str
    title: str
    artist: str | None = None
    lyrics: list[LyricItem]
    melody_notes: list[MelodyNote]
    audio_url: str  # the accompaniment, playable by a browser
    vocal_audio_url: str | None = None  # the isolated vocals, if available


class IngestResponse(BaseModel):
    song_id: str
    status: Literal["queued"]
    command: Literal["split", "extract_melody"]
    status_url: str


class SongSummary(BaseModel):
    song_id: str
    title: str
    artist: str | None = None
    created_at: float
    status: Literal["queued", "processing", "completed", "failed"]


class SongStatus(BaseModel):
    song_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    progress: int
    stages: dict[str, StageState]
    error: str | None = None
