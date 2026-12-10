"""HTTP API of the music folders: the folders a host added, their index, and importing from it.

* ``GET /api/v1/music/folders``            the folders, with their scan status and file counts
* ``GET /api/v1/music/browse?path=``       the subfolders under the mounted music root, to pick one (host)
* ``POST /api/v1/music/folders``           ``{path, label?}``: add a folder (host)
* ``DELETE /api/v1/music/folders/{id}``    forget a folder and its index; the files stay (host)
* ``POST /api/v1/music/scan``              ``{folder_id?}``: scan one folder or all in the background (host)
* ``GET /api/v1/music/scan/{job_id}``      how far a scan has got (host)
* ``POST /api/v1/music/lookup``           ``{folder_id?, limit?}``: ask LRCLIB for timed lyrics of files that lack them (host)
* ``GET /api/v1/music/files``              the indexed files, paged, with search and filters
* ``POST /api/v1/music/files/import``      ``{ids}``: import chosen indexed files (host or key)

Every path is relative to the music root (MUSIC_ROOT, mounted read-only) and resolved with ``music_scan.inside``: a ``..``,
an absolute path or a link out of the root is refused. Nothing here writes into the folders.
"""

import os
from collections.abc import Awaitable
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from api import Cat, Config, Pub, Store
from auth import require_host, require_host_or_key
from deps import get_lookup_client, get_music_jobs, get_music_library
from host_audit import Actor
from lookups import LRCLIB, RateLimiter
from lyrics_jobs import BackfillJob, BackfillJobs, BackfillRunning, JobState, Progress
from music_index import ScanCounts, scan_all, scan_folder
from music_library import MAX_PAGE_SIZE, FolderExistsError, FolderInfo, IndexedFile, MusicLibrary, ScanStatus
from music_lrclib import LookupCounts, look_up_lyrics
from music_routes import MAX_IMPORT, NOT_INSIDE, ImportResult, Scanner, import_one
from music_scan import OutsideFolderError, inside
from settings import Settings, get_settings

router = APIRouter()

Library = Annotated[MusicLibrary | None, Depends(get_music_library)]
Jobs = Annotated[BackfillJobs[ScanCounts], Depends(get_music_jobs)]
FolderPath = Annotated[str, Field(min_length=1, max_length=1000)]


def music_root(settings: Annotated[Settings, Depends(get_settings)]) -> Path | None:
    return Path(settings.music_root) if settings.music_root else None


Root = Annotated[Path | None, Depends(music_root)]


def _need_root(root: Path | None) -> Path:
    if root is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No music folder is mounted")
    return root


def _need_library(library: MusicLibrary | None) -> MusicLibrary:
    if library is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    return library


def _inside_or_400(root: Path, relative: str) -> Path:
    try:
        return inside(root, relative)
    except OutsideFolderError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, NOT_INSIDE) from err


def _existing_folder(root: Path | None, relative: str) -> tuple[Path, Path]:
    """(the music root, the folder ``relative`` names inside it): 404 without a root or such a folder, 400 outside the root."""
    base = _need_root(root).resolve()
    real, top = os.path.realpath(_inside_or_400(base, relative)), os.path.realpath(base)
    if real == top:
        folder = top
    elif real.startswith(top + os.sep):  # checked before any filesystem call on the path
        folder = real
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, NOT_INSIDE)
    if not os.path.isdir(folder):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such folder")
    return base, Path(folder)


class FolderOut(BaseModel):
    folder_id: int
    path: str
    label: str
    added_by: str
    created_at: str
    last_scan_at: str | None
    scan_status: ScanStatus
    file_count: int

    @classmethod
    def of(cls, folder: FolderInfo) -> "FolderOut":
        return cls(
            folder_id=folder.folder_id,
            path=folder.path,
            label=folder.label,
            added_by=folder.added_by,
            created_at=folder.created_at.isoformat(),
            last_scan_at=folder.last_scan_at.isoformat() if folder.last_scan_at else None,
            scan_status=folder.scan_status,
            file_count=folder.file_count,
        )


class FolderListing(BaseModel):
    configured: bool
    folders: list[FolderOut]


@router.get("/api/v1/music/folders")
async def list_folders(root: Root, library: Library) -> FolderListing:
    if root is None or library is None:
        return FolderListing(configured=False, folders=[])
    return FolderListing(configured=True, folders=[FolderOut.of(f) for f in await library.folders()])


class BrowseFolder(BaseModel):
    name: str
    path: str


class Browsing(BaseModel):
    path: str
    parent: str | None
    folders: list[BrowseFolder]


def _subfolders(base: Path, directory: Path) -> list[Path]:
    """The folders directly in ``directory`` that are visible (not hidden) and really inside ``base``."""
    real, root = os.path.realpath(directory), os.path.realpath(base)
    if real == root:
        folder = root
    elif real.startswith(root + os.sep):  # checked before any filesystem call on the path
        folder = real
    else:
        raise OutsideFolderError(str(directory))
    found = [
        Path(entry.path)
        for entry in os.scandir(folder)
        if entry.is_dir() and not entry.name.startswith(".") and Path(entry.path).resolve().is_relative_to(base)
    ]
    return sorted(found, key=lambda p: p.name.casefold())


@router.get("/api/v1/music/browse", dependencies=[Depends(require_host)])
async def browse(root: Root, path: Annotated[str, Query(min_length=1, max_length=1000)] = ".") -> Browsing:
    """The subfolders of a folder under the music root, so a host can pick one to add."""
    base, directory = _existing_folder(root, path)
    try:
        children = _subfolders(base, directory)
    except PermissionError as err:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That folder cannot be read") from err
    here = directory.relative_to(base)
    return Browsing(
        path=here.as_posix(),
        parent=None if directory == base else here.parent.as_posix(),
        folders=[BrowseFolder(name=c.name, path=c.relative_to(base).as_posix()) for c in children],
    )


class AddFolder(BaseModel):
    path: FolderPath
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None


@router.post("/api/v1/music/folders", status_code=status.HTTP_201_CREATED)
async def add_folder(
    body: AddFolder, root: Root, library: Library, actor: Annotated[Actor, Depends(require_host)]
) -> FolderOut:
    base, directory = _existing_folder(root, body.path)
    relative = directory.relative_to(base).as_posix()
    label = body.label or (directory.name if directory != base else "Music")
    try:
        return FolderOut.of(await _need_library(library).add_folder(relative, label, actor.name))
    except FolderExistsError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, "That folder is already in the list") from err


@router.delete(
    "/api/v1/music/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_host)]
)
async def remove_folder(folder_id: int, library: Library) -> Response:
    """Forget a folder and its index. The files on disk are never touched."""
    if not await _need_library(library).remove_folder(folder_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such folder")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ScanRequest(BaseModel):
    folder_id: int | None = None  # None: every folder


class ScanCountsOut(BaseModel):
    added: int
    updated: int
    unchanged: int
    removed: int


class ScanStatusOut(BaseModel):
    job_id: str
    state: JobState
    total: int
    processed: int
    counts: ScanCountsOut
    error: str | None = None

    @classmethod
    def of(cls, job: BackfillJob[ScanCounts]) -> "ScanStatusOut":
        return cls(
            job_id=job.job_id,
            state=job.state,
            total=job.total,
            processed=job.processed,
            counts=ScanCountsOut(**asdict(job.counts)),
            error=job.error,
        )


@router.post(
    "/api/v1/music/scan",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=ScanStatusOut,
    dependencies=[Depends(require_host)],
    responses={409: {"description": "a scan is already running; its job_id is in the body"}},
)
async def start_scan(
    body: ScanRequest, root: Root, library: Library, jobs: Jobs, response: Response
) -> ScanStatusOut | JSONResponse:
    """Scan one folder (or all) in the background and return the job at once: poll its status."""
    base = _need_root(root)
    index = _need_library(library)
    one = None
    if body.folder_id is not None:
        one = await index.folder(body.folder_id)
        if one is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such folder")

    def work(progress: Progress[ScanCounts]) -> Awaitable[ScanCounts]:
        return scan_folder(index, base, one, progress) if one is not None else scan_all(index, base, progress)

    try:
        job = jobs.start(work)
    except BackfillRunning as running:
        return JSONResponse(
            {"detail": "a scan is already running", **ScanStatusOut.of(running.job).model_dump()},
            status_code=status.HTTP_409_CONFLICT,
        )
    response.headers["Location"] = f"/api/v1/music/scan/{job.job_id}"
    return ScanStatusOut.of(job)


@router.get("/api/v1/music/scan/{job_id}", dependencies=[Depends(require_host)])
async def scan_status(job_id: str, jobs: Jobs) -> ScanStatusOut:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such scan")
    return ScanStatusOut.of(job)


MAX_LOOKUP = 100  # files in one lookup request: each waits its turn at LRCLIB's pace


def lrclib_limiter() -> RateLimiter:
    return LRCLIB


LookupClient = Annotated[httpx.AsyncClient, Depends(get_lookup_client)]


class LookupRequest(BaseModel):
    folder_id: int | None = None  # None: every folder
    limit: Annotated[int, Field(ge=1, le=MAX_LOOKUP)] = 20


class LookupResult(BaseModel):
    checked: int
    found: int
    remaining: int  # files still waiting for a lookup: call again
    failed: int  # requests that failed (those files stay unchecked and are tried again): LRCLIB may be down

    @classmethod
    def of(cls, counts: LookupCounts) -> "LookupResult":
        return cls.model_validate(
            counts, from_attributes=True
        )  # every count the lookup keeps, so a new one needs no copy here


@router.post("/api/v1/music/lookup", dependencies=[Depends(require_host)])
async def lookup_lyrics(
    body: LookupRequest, library: Library, client: LookupClient, settings: Annotated[Settings, Depends(get_settings)]
) -> LookupResult:
    """Ask LRCLIB for timed lyrics of files that have none; ENRICH_ONLINE=0 stops it."""
    index = _need_library(library)
    if not settings.enrich_online:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Online lookups are switched off (ENRICH_ONLINE=0)")
    if body.folder_id is not None and await index.folder(body.folder_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such folder")
    counts = await look_up_lyrics(index, client, lrclib_limiter(), folder_id=body.folder_id, limit=body.limit)
    return LookupResult.of(counts)


class FileOut(BaseModel):
    file_id: int
    folder_id: int
    path: str  # in its folder
    root_path: str  # in the music root: what the art and lookup routes take
    title: str
    artist: str | None
    album: str | None
    duration: float | None
    has_lyrics: bool
    has_word_timing: bool
    has_pitch: bool
    lyrics: str | None  # "synced", "plain" or None
    lyrics_source: str | None
    art_from: str | None
    song_id: str | None
    name_unknown: bool  # the tags hold a placeholder ("Track 01") and no name was chosen
    renamed_from: str | None  # the file's path in its folder before the game renamed it: Undo puts it back

    @classmethod
    def of(cls, file: IndexedFile) -> "FileOut":
        return cls(
            file_id=file.file_id,
            folder_id=file.folder_id,
            path=file.path,
            root_path=file.root_path,
            title=file.title,
            artist=file.artist,
            album=file.album,
            duration=file.duration,
            has_lyrics=file.lyrics_found,
            has_word_timing=file.has_word_timing,
            has_pitch=file.has_pitch,
            lyrics=file.lyrics_kind,
            lyrics_source=file.lyrics_source,
            art_from=file.art_from,
            song_id=file.song_id,
            name_unknown=file.name_unknown,
            renamed_from=file.renamed_from,
        )


class FileListing(BaseModel):
    configured: bool  # a music root is mounted and the catalog database is there
    total: int
    page: int
    page_size: int
    files: list[FileOut]


@router.get("/api/v1/music/files")
async def list_files(
    root: Root,
    library: Library,
    *,
    folder_id: int | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    imported: bool | None = None,
    has_lyrics: bool | None = None,
    has_word_timing: bool | None = None,
    has_pitch: bool | None = None,
    name_unknown: bool | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
) -> FileListing:
    """Indexed files by artist, album and path; every word of ``q`` must appear in the title, artist, album or path."""
    if root is None or library is None:
        return FileListing(configured=False, total=0, page=page, page_size=page_size, files=[])
    found = await library.search(
        folder_id=folder_id,
        q=q,
        imported=imported,
        has_lyrics=has_lyrics,
        has_word_timing=has_word_timing,
        has_pitch=has_pitch,
        name_unknown=name_unknown,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return FileListing(
        configured=True, total=found.total, page=page, page_size=page_size, files=[FileOut.of(f) for f in found.files]
    )


class ImportFiles(BaseModel):
    ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=MAX_IMPORT)


class ImportedFile(ImportResult):
    file_id: int


class ImportedFiles(BaseModel):
    results: list[ImportedFile]


@router.post("/api/v1/music/files/import", dependencies=[Depends(require_host_or_key)])
async def import_files(
    body: ImportFiles, scanner: Scanner, library: Library, store: Store, publisher: Pub, settings: Config, catalog: Cat
) -> ImportedFiles:
    """Put the chosen indexed files in the catalog, one result per id, through the same path as the paths import."""
    index = _need_library(library)
    if scanner is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No music folder is mounted")
    if catalog is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the song catalog is not configured")
    ids = list(dict.fromkeys(body.ids))
    known = {f.file_id: f for f in await index.files(ids)}
    results: list[ImportedFile] = []
    for file_id in ids:
        file = known.get(file_id)
        if file is None:
            results.append(ImportedFile(file_id=file_id, path="", status="failed", reason="No such indexed file"))
            continue
        cover = await index.online_cover(file_id)  # one a lookup found, for a file with none of its own
        done = await import_one(file.root_path, scanner, store, publisher, settings, catalog, found_cover=cover)
        if done.song_id and done.status != "failed":
            await index.mark_imported(file_id, done.song_id)
        results.append(ImportedFile(file_id=file_id, **done.model_dump()))
    return ImportedFiles(results=results)
