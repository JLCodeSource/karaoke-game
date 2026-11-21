"""Response models of the karaoke_app API. The song package itself is defined in shared/schemas/song_package.py."""

from typing import Literal

from pydantic import BaseModel, Field

from shared.schemas.song_package import LyricItem

StageState = Literal["none", "pending", "processing", "complete", "error"]


class MelodyNote(BaseModel):
    pitch: int  # MIDI pitch
    start: float
    duration: float


class EditedNote(MelodyNote):
    """A note in a correction: checked, unlike extracted notes, which are served as they are."""

    pitch: int = Field(ge=0, le=127)
    start: float = Field(ge=0)
    duration: float = Field(gt=0, le=30)


class SongData(BaseModel):
    song_id: str
    title: str
    artist: str | None = None
    lyrics: list[LyricItem]
    melody_notes: list[MelodyNote]
    audio_url: str  # the accompaniment, playable by a browser
    vocal_audio_url: str | None = None  # the isolated vocals, if available
    melody_edited: bool = False  # the notes are a corrected copy (see PUT /api/v1/songs/{id}/melody)


class MelodyEdit(BaseModel):
    notes: list[EditedNote] = Field(max_length=20000)


class MelodyVersions(BaseModel):
    original: list[MelodyNote]
    edited: list[MelodyNote] | None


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
