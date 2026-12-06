"""Scanning a registered folder into the index (stub: filled in by the next commit)."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from music_library import FolderInfo, MusicLibrary


@dataclass
class ScanCounts:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0


async def scan_folder(
    library: MusicLibrary, root: Path, folder: FolderInfo, progress: Callable[[ScanCounts, int, int], None] | None = None
) -> ScanCounts:
    raise NotImplementedError


async def scan_all(library: MusicLibrary, root: Path, progress: Callable[[ScanCounts, int, int], None]) -> ScanCounts:
    raise NotImplementedError
