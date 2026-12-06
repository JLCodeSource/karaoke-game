"""Reading UltraStar ``.txt`` song files (stub: filled in by the next commit)."""

from dataclasses import dataclass, field

from models import MelodyNote
from shared.schemas.lyric_alignment import WordTimedLyrics
from shared.schemas.song_package import LyricItem

MAX_BYTES = 1_000_000
MAX_NOTES = 20_000


class UltraStarError(ValueError):
    """The file is not an UltraStar song this game can read."""


@dataclass(frozen=True)
class UltraStarNote:
    start: float  # seconds from the start of the audio
    duration: float
    pitch: int  # MIDI
    text: str  # the syllable, as written (a leading or trailing space marks a word edge)
    part: int = 1
    golden: bool = False
    freestyle: bool = False
    rap: bool = False
    line: int = 0  # index of the line it belongs to, within its part


@dataclass(frozen=True)
class UltraStarSong:
    title: str = ""
    artist: str | None = None
    audio: str | None = None
    bpm: float = 0.0
    gap: float = 0.0
    video: str | None = None
    cover: str | None = None
    language: str | None = None
    version: str | None = None
    relative: bool = False
    duet: bool = False
    notes: list[UltraStarNote] = field(default_factory=list)

    def lyric_lines(self) -> list[LyricItem]:
        return []

    def word_lyrics(self) -> WordTimedLyrics:
        return WordTimedLyrics(lines=[], source="ultrastar")

    def melody(self) -> list[MelodyNote]:
        return []


def parse_ultrastar(data: bytes, *, max_bytes: int = MAX_BYTES, max_notes: int = MAX_NOTES) -> UltraStarSong:
    _ = (data, max_bytes, max_notes)  # a stub until the parser exists
    return UltraStarSong()
