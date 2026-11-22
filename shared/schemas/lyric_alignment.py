"""Lyrics aligned to the vocal stem, stored beside the original lyrics (``{id}.aligned.json``)."""

from pydantic import BaseModel, Field

from shared.schemas.song_package import LyricItem


class AlignedLine(BaseModel):
    text: str
    start: float = Field(ge=0)
    duration: float = Field(gt=0)
    words: list[LyricItem]


class AlignedLyrics(BaseModel):
    method: str = "vocal-activity"
    offset: float  # the shift found against the stored times (seconds; positive: the lyrics sat too early)
    confidence: float = Field(ge=0, le=1)  # share of the singing that falls inside a lyric line
    lines: list[AlignedLine]

    def line_items(self) -> list[LyricItem]:
        return [LyricItem(text=line.text, start=line.start, duration=line.duration) for line in self.lines]

    def word_items(self) -> list[LyricItem]:
        return [word for line in self.lines for word in line.words]
