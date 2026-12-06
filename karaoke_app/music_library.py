"""The music index in Postgres (stub: filled in by the next commit)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

ScanStatus = Literal["never", "scanning", "done", "failed"]


class FolderExistsError(ValueError):
    """The folder is already in the list."""


@dataclass(frozen=True)
class FolderInfo:
    folder_id: int
    path: str
    label: str
    added_by: str
    created_at: datetime
    last_scan_at: datetime | None
    scan_status: ScanStatus
    file_count: int


@dataclass(frozen=True)
class IndexedFile:
    file_id: int
    folder_id: int
    path: str
    title: str
    artist: str | None
    album: str | None
    duration: float | None
    lyrics_found: bool
    lyrics_kind: str | None
    lyrics_source: str | None
    art_from: str | None
    pitch_found: bool | None
    song_id: str | None


@dataclass(frozen=True)
class FilePage:
    total: int
    files: list[IndexedFile]


class MusicLibrary:
    def __init__(self, sessions: object) -> None:
        self.sessions = sessions

    async def add_folder(self, path: str, label: str, added_by: str) -> FolderInfo:
        raise NotImplementedError

    async def folders(self) -> list[FolderInfo]:
        raise NotImplementedError

    async def remove_folder(self, folder_id: int) -> bool:
        raise NotImplementedError

    async def search(
        self,
        *,
        folder_id: int | None = None,
        q: str | None = None,
        has_lyrics: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> FilePage:
        raise NotImplementedError
