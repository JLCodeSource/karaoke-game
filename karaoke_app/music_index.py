"""Scanning registered folders into the index: incremental on size and mtime, read-only, with progress.

A folder's tags and sidecar lyrics are read by ``music_scan.MusicScanner``; this module only decides what is new, changed
or gone, and keeps the index and the folder's scan status in step. A folder that cannot be scanned leaves its index as it
was, so a drive that is not mounted is never mistaken for a folder somebody emptied.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from music_library import FolderInfo, MusicLibrary
from music_scan import MusicScanner, inside
from shared.utils.logger import logger

ScanProgress = Callable[["ScanCounts", int, int], None]  # counts so far, files done, files in all


@dataclass
class ScanCounts:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    removed: int = 0

    def __add__(self, other: "ScanCounts") -> "ScanCounts":
        return ScanCounts(
            self.added + other.added,
            self.updated + other.updated,
            self.unchanged + other.unchanged,
            self.removed + other.removed,
        )


async def scan_folder(
    library: MusicLibrary, root: Path, folder: FolderInfo, progress: ScanProgress | None = None
) -> ScanCounts:
    """Bring the index of one folder up to date. OutsideFolderError or FileNotFoundError (the folder is marked failed)."""
    await library.set_scan_status(folder.folder_id, "scanning")
    try:
        scanner = MusicScanner(inside(root, folder.path))
        known = await library.known_files(folder.folder_id)
        on_progress = (lambda done, total: progress(ScanCounts(), done, total)) if progress else None
        found = await asyncio.to_thread(scanner.changes, known, on_progress)
        await library.apply_scan(folder.folder_id, found.read, found.unchanged, found.gone)
    except BaseException:
        await library.set_scan_status(folder.folder_id, "failed")
        raise
    await library.set_scan_status(folder.folder_id, "done")
    new = sum(1 for file, _ in found.read if file.path not in known)
    return ScanCounts(added=new, updated=len(found.read) - new, unchanged=len(found.unchanged), removed=len(found.gone))


async def scan_all(library: MusicLibrary, root: Path, progress: ScanProgress) -> ScanCounts:
    """Scan every folder in turn, reporting one running total. A folder that fails is marked so and the rest go on."""
    counts = ScanCounts()
    finished = 0  # files in the folders already scanned
    for folder in await library.folders():

        def report(_counts: ScanCounts, done: int, total: int, so_far: ScanCounts = counts, before: int = finished) -> None:
            progress(so_far, before + done, before + total)

        try:
            result = await scan_folder(library, root, folder, report)
        except (OSError, ValueError):  # a folder that is gone or outside the root; its status says so
            logger.warning("music folder %d could not be scanned", folder.folder_id)
            continue
        counts += result
        finished += result.added + result.updated + result.unchanged
    return counts
