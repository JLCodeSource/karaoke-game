"""Response models of the karaoke_app API. The song package itself is defined in shared/schemas/song_package.py."""

from typing import Any, Literal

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
    lyric_offset: float = 0.0  # seconds to add to every lyric time (lyrics timed to a slightly different recording)


class IngestResponse(BaseModel):
    song_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    command: Literal["split", "extract_melody"] | None  # None when the song already existed
    status_url: str
    existing: bool = False  # True when source_ref matched a song already in the catalog


SongStatusName = Literal["queued", "processing", "completed", "failed"]


class SongSummary(BaseModel):
    song_id: str
    title: str
    artist: str | None = None
    created_at: float
    status: SongStatusName
    source_ref: str | None = None  # only known with the catalog
    has_lyrics: bool | None = None  # only known with the catalog
    difficulty: dict[str, Any] | None = None  # stars and the facts behind them; only known with the catalog


class SongStatus(BaseModel):
    song_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    progress: int
    stages: dict[str, StageState]
    error: str | None = None
