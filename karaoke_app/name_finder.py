"""Finding the real title and artist of a song whose tags hold a placeholder (see placeholder_names.py)."""

from dataclasses import dataclass
from typing import Literal

Source = Literal["cue", "playlist", "folder", "fingerprint"]


@dataclass(frozen=True)
class Candidate:
    title: str
    artist: str
    source: Source
    score: float  # 0..1: how sure the source is, before the length is compared
    length: float | None = None  # seconds, when the source knows the recording's length
    recording_id: str | None = None


@dataclass(frozen=True)
class Sibling:
    """Another audio file in the same folder, as its tags read."""

    filename: str
    title: str | None
    artist: str | None
    album: str | None


@dataclass(frozen=True)
class NameItem:
    """A song to name: what its tags say, where it sits, and the cue and playlist texts of its folder."""

    filename: str
    title: str | None
    artist: str | None
    album: str | None
    duration: float | None
    folder_name: str = ""
    siblings: tuple[Sibling, ...] = ()
    playlists: tuple[tuple[str, str], ...] = ()  # (file name, text) of each .cue, .m3u and .m3u8 beside it


@dataclass(frozen=True)
class CueTrack:
    number: int
    title: str
    performer: str | None


@dataclass(frozen=True)
class PlaylistEntry:
    filename: str  # the last part of the entry's path
    title: str | None
    artist: str | None
    length: float | None = None  # seconds, from the entry's EXTINF line


def parse_cue(text: str) -> list[CueTrack]:
    del text
    return []


def parse_playlist(text: str) -> list[PlaylistEntry]:
    del text
    return []


def context_candidates(item: NameItem) -> list[Candidate]:
    del item
    return []


def rank_candidates(candidates: list[Candidate], duration: float | None) -> list[Candidate]:
    del candidates, duration
    return []
