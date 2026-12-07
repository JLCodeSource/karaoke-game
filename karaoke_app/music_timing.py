"""What timing data a song file already has beside it: an UltraStar file (words and pitch), or a lyric file.

Sidecars share the audio file's name. They are tried in this order and the first that parses wins: UltraStar ``.txt``,
``.lrc``, ``.ttml``, ``.ass`` and ``.ssa``. A file that cannot be read or parsed is skipped, not an error.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from lyric_formats import LyricFormatError, parse_lyrics_file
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
class SidecarTiming:
    source: str
    has_word_timing: bool
    has_pitch: bool


def _timing_of(path: Path, source: str, data: bytes) -> SidecarTiming | None:
    try:
        if source == ULTRASTAR_SOURCE:
            song = parse_ultrastar(data)
            return (
                SidecarTiming(source, has_word_timing=bool(song.lyric_lines()), has_pitch=bool(song.notes))
                if song.lyric_lines()
                else None
            )
        parsed = parse_lyrics_file(path.name, data)
    except (UltraStarError, LyricFormatError):
        return None
    return SidecarTiming(source, has_word_timing=bool(parsed.word_lines), has_pitch=False) if parsed.lines else None


def sidecar_timing(song: Path, read: ReadSidecar) -> SidecarTiming | None:
    """The timing the first readable sidecar of ``song`` carries; None when there is none."""
    for suffix, source in SIDECARS:
        sidecar = song.with_suffix(suffix)
        if (data := read(sidecar)) is not None and (found := _timing_of(sidecar, source, data)) is not None:
            return found
    return None
