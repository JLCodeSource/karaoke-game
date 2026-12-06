"""Karaoke lyric files (LRC, enhanced LRC, TTML, ASS/SSA) read into the catalog's lines and word timings."""

from dataclasses import dataclass

from lookups import TimedLine
from shared.schemas.song_package import LyricItem

MAX_LINES = 20_000


class LyricFormatError(ValueError):
    """A lyric file that cannot be read; the message says why."""


@dataclass(frozen=True)
class ParsedLyrics:
    lines: tuple[LyricItem, ...]
    word_lines: tuple[TimedLine, ...]  # empty when the file times lines only


def parse_lyrics_file(filename: str | None, data: bytes) -> ParsedLyrics:
    del filename, data  # stub: the parsers come with the feat commit
    return ParsedLyrics((), ())
