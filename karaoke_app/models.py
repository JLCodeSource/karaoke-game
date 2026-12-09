"""Response models of the karaoke_app API. The song package itself is defined in shared/schemas/song_package.py."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, SerializerFunctionWrapHandler, StringConstraints, model_serializer

from shared.schemas.song_package import LyricItem, SeparationQuality

StageState = Literal["none", "pending", "processing", "complete", "error"]


class MelodyNote(BaseModel):
    pitch: int  # MIDI pitch
    start: float
    duration: float
    # set by an UltraStar import; a note that has none of them is served as detected notes always were
    part: int = 1  # the duet part that sings it
    golden: bool = False
    freestyle: bool = False  # sung freely: the pitch is not scored
    rap: bool = False

    @model_serializer(mode="wrap")
    def _without_defaults(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for name in ("part", "golden", "freestyle", "rap"):
            if data.get(name) == type(self).model_fields[name].default:
                del data[name]
        return data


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
    lyric_offset: float = 0.0  # seconds to add to every lyric time (lyrics timed to a slightly different recording)
    melody_edited: bool = False  # the notes are a corrected copy (see PUT /api/v1/songs/{id}/melody)
    lyrics_edited: bool = False  # the lines are a host's corrected copy (see PUT /api/v1/songs/{id}/lyric-lines)
    lyrics_aligned: bool = False  # ``lyrics`` are the lines aligned to the vocal stem (the original is kept)
    lyric_words: list[LyricItem] | None = None  # per-word times of the aligned lyrics
    plain_lyrics: list[str] = Field(default_factory=list)  # untimed lines, until they are timed to the vocals
    lyrics_status: str | None = None  # what the lyrics lookup found ("not_found", "plain_only", ...), if it ran
    lyrics_reason: str | None = None  # in words, when the lookup found nothing usable
    cover_url: str | None = None  # the cover art, when the song has one


class StemOptions(BaseModel):
    active: str | None  # the separation option whose stems play (None: stems from before options were kept)
    options: list[str]  # the options the song has stems for
    stems: dict[str, list[str]] = Field(default_factory=dict)  # option -> the stems it kept apart (drums, bass, ...)


class ChooseStems(BaseModel):
    option: SeparationQuality | Literal["supplied"]  # an option of the registry, or the stems uploaded with the song


class MelodyEdit(BaseModel):
    notes: list[EditedNote] = Field(max_length=20000)


class MelodyVersions(BaseModel):
    original: list[MelodyNote]
    edited: list[MelodyNote] | None


MAX_LINE_TEXT = 300


class EditedLine(BaseModel):
    """A lyric line in a host's correction: its text trimmed and checked, and a plausible time."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LINE_TEXT)]
    start: float = Field(ge=0)
    duration: float = Field(gt=0, le=60)


class LyricLinesEdit(BaseModel):
    lines: list[EditedLine] = Field(max_length=2000)


class LyricLineVersions(BaseModel):
    original: list[LyricItem]
    edited: list[LyricItem] | None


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
    has_cover: bool | None = None  # only known with the catalog
    difficulty: dict[str, Any] | None = None  # stars and the facts behind them; only known with the catalog


class SongStatus(BaseModel):
    song_id: str
    status: Literal["queued", "processing", "completed", "failed"]
    progress: int
    stages: dict[str, StageState]
    error: str | None = None
    options: dict[str, StageState] = {}  # each separation option's own state: the first run's and the later ones'
