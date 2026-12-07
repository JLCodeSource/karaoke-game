"""What timing data a song file already has beside it: an UltraStar file (words and pitch), or a lyric file.

Sidecars share the audio file's name. They are tried in this order and the first that parses wins: UltraStar ``.txt``,
``.lrc``, ``.ttml``, ``.ass`` and ``.ssa``. A file that cannot be read or parsed is skipped, not an error.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from lyric_formats import LyricFormatError, file_word_timing, parse_lyrics_file
from models import MelodyNote
from shared.schemas.lyric_alignment import WordTimedLyrics
from shared.schemas.song_package import LyricItem
from ultrastar import UltraStarError, parse_ultrastar

ULTRASTAR_SOURCE = "ultrastar file"
LRC_SOURCE = "lrc file"
SIDECARS = (
    (".txt", ULTRASTAR_SOURCE),
    (".lrc", LRC_SOURCE),
    (".ttml", "ttml file"),
    (".ass", "ass file"),
    (".ssa", "ass file"),
)

ReadSidecar = Callable[[Path], bytes | None]  # a sidecar's bytes: None when it is missing, too big or links out of the folder


@dataclass(frozen=True)
class Sidecar:
    """What a sidecar carries: timed lines, and word timing and melody notes when it has them."""

    source: str
    lines: list[LyricItem]
    word_lyrics: WordTimedLyrics | None = None
    melody: list[MelodyNote] | None = None

    @property
    def has_word_timing(self) -> bool:
        return self.word_lyrics is not None

    @property
    def has_pitch(self) -> bool:
        return self.melody is not None


def _read(path: Path, source: str, data: bytes) -> Sidecar | None:
    try:
        if source == ULTRASTAR_SOURCE:
            song = parse_ultrastar(data)
            lines = song.lyric_lines()
            return Sidecar(source, lines, song.word_lyrics(), song.melody() or None) if lines else None
        parsed = parse_lyrics_file(path.name, data)
    except (UltraStarError, LyricFormatError):
        return None
    return Sidecar(source, list(parsed.lines), file_word_timing(parsed)) if parsed.lines else None


def read_sidecar(song: Path, read: ReadSidecar) -> Sidecar | None:
    """The first readable sidecar of ``song`` with what it carries; None when there is none."""
    for suffix, source in SIDECARS:
        sidecar = song.with_suffix(suffix)
        if (data := read(sidecar)) is not None and (found := _read(sidecar, source, data)) is not None:
            return found
    return None
