"""Lyrics with word timing, stored beside the original lyrics: aligned to the vocal stem (``{id}.aligned.json``) or
as LRCLIB timed them (``{id}.words.json``)."""

from pydantic import BaseModel, Field

from shared.schemas.song_package import LyricItem


class AlignedLine(BaseModel):
    text: str
    start: float = Field(ge=0)
    duration: float = Field(gt=0)
    words: list[LyricItem]


class TimedLyrics(BaseModel):
    lines: list[AlignedLine]

    def line_items(self) -> list[LyricItem]:
        return [LyricItem(text=line.text, start=line.start, duration=line.duration) for line in self.lines]

    def word_items(self) -> list[LyricItem]:
        return [word for line in self.lines for word in line.words]


class AlignedLyrics(TimedLyrics):
    method: str = "vocal-activity"
    offset: float  # the shift found against the stored times (seconds; positive: the lyrics sat too early)
    confidence: float = Field(ge=0, le=1)  # share of the singing that falls inside a lyric line


class WordTimedLyrics(TimedLyrics):
    """Word timing from LRCLIB's lyricsfile or from an uploaded lyrics file (``source`` says which): the starting point of
    an alignment, and word highlighting on its own."""

    source: str = "lrclib"
    record_id: int | None = None
