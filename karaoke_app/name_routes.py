"""HTTP API for naming songs whose tags hold a placeholder ("Track 01", "Unknown Artist"): all for hosts.

* ``GET  /api/v1/music/files/{id}/names``       candidate names: from the folder around the file, and from its audio
  fingerprint (AcoustID, then MusicBrainz) when an AcoustID key is set.
  Sends the fingerprint, not the file.
* ``POST /api/v1/music/files/{id}/name``        ``{title, artist, rename?}``: keep the chosen name in the game's
  database; with ``rename`` also rename the file on disk (the folder must be mounted read-write: MUSIC_READ_ONLY=false)
* ``POST /api/v1/music/files/{id}/name/undo``   rename the file back while its old name is free

Nothing changes without a host's request. A rename stays in the file's folder, never overwrites a file, and goes
into the host audit log with the old and new names.
"""

import os
import posixpath
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, StringConstraints

from admin_settings_routes import SettingsDep
from app_settings import ACOUSTID_KEY, AppSettings, renaming_allowed, secret_and_source
from auth import get_host_audit, require_host
from file_rename import ClashError, InvalidNameError, ReadOnlyError, RenameError, filename_for, rename_in_folder
from host_audit import Actor, HostAudit, log_host_action
from lookups import LookupFailedError
from music_folders_routes import FileOut, Library, LookupClient, Root, _need_library, _need_root
from music_library import IndexedFile, MusicLibrary
from music_scan import OutsideFolderError, inside
from name_finder import MAX_PLAYLIST_BYTES, NameItem, Sibling, context_candidates, find_name_candidates
from settings import Settings, get_settings

router = APIRouter()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
PLAYLIST_SUFFIXES = (".cue", ".m3u", ".m3u8")
MAX_PLAYLISTS = 10  # cue sheets and playlists read from one folder
READ_ONLY = "The music folder is read-only for the app, so no file can be renamed (docs/storage.md)"
RENAMING_OFF = "Renaming files is off; an administrator can turn it on in the Admin page's settings"


class CandidateOut(BaseModel):
    title: str
    artist: str
    source: str  # "cue", "playlist", "folder" or "fingerprint"
    score: float
    length: float | None


class NameCandidates(BaseModel):
    candidates: list[CandidateOut]
    online: bool  # fingerprint lookups are on (an AcoustID key is set and ENRICH_ONLINE is not 0)
    lookup_failed: bool  # an online request failed: the candidates are only what the folder gave
    can_rename: bool  # the music folder is mounted read-write


class ChosenName(BaseModel):
    title: Name
    artist: Name
    rename: bool = False


def _directory_of(root: Path, root_path: str) -> str | None:
    """The real directory of a music file, or None when its path leads out of the music root."""
    base = os.path.realpath(root)
    source = os.path.realpath(os.path.join(base, root_path))
    if not source.startswith(base + os.sep):
        return None
    return os.path.dirname(source)


def _can_write(root: Path, file: IndexedFile, settings: Settings) -> bool:
    """The mount is read-write, and the app may write in the directory the file is in."""
    directory = _directory_of(root, file.root_path)
    return settings.music_writable and directory is not None and os.access(directory, os.W_OK)


async def _require_renaming(root: Path, file: IndexedFile, settings: Settings, stored: AppSettings | None) -> None:
    """Refuse (409) unless the app can write there and an administrator allows renaming."""
    if not _can_write(root, file, settings):
        raise HTTPException(status.HTTP_409_CONFLICT, READ_ONLY)
    if not await renaming_allowed(stored):
        raise HTTPException(status.HTTP_409_CONFLICT, RENAMING_OFF)


async def _file(library: MusicLibrary | None, file_id: int) -> tuple[MusicLibrary, IndexedFile]:
    index = _need_library(library)
    found = await index.files([file_id])
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such indexed file")
    return index, found[0]


def _playlists(root: Path, root_path: str) -> tuple[tuple[str, str], ...]:
    """The cue sheets and playlists in the file's directory (name and text), each at most ``MAX_PLAYLIST_BYTES``."""
    base = os.path.realpath(root)
    directory = _directory_of(root, root_path)
    if directory is None:
        return ()
    found: list[tuple[str, str]] = []
    for name in sorted(os.listdir(directory)):
        if not name.lower().endswith(PLAYLIST_SUFFIXES) or len(found) >= MAX_PLAYLISTS:
            continue
        path = os.path.realpath(os.path.join(directory, name))
        if not path.startswith(base + os.sep) or not os.path.isfile(path) or os.path.getsize(path) > MAX_PLAYLIST_BYTES:
            continue
        with open(path, encoding="utf-8", errors="replace") as handle:  # the path was checked just above
            found.append((name, handle.read()))
    return tuple(found)


async def name_item(index: MusicLibrary, root: Path, file: IndexedFile) -> NameItem:
    here = posixpath.dirname(file.root_path)  # the file's own directory: a subfolder of the registered folder, maybe
    neighbours = (await index.search(folder_id=file.folder_id, limit=200)).files
    siblings = tuple(
        Sibling(posixpath.basename(f.path), None if f.name_unknown else f.title, f.artist, f.album)
        for f in neighbours
        if f.file_id != file.file_id and posixpath.dirname(f.root_path) == here
    )
    return NameItem(
        filename=posixpath.basename(file.path),
        title=file.title,
        artist=file.artist,
        album=file.album,
        duration=file.duration,
        folder_name=posixpath.basename(here.rstrip("/")),
        siblings=siblings,
        playlists=_playlists(root, file.root_path),
    )


@router.get("/api/v1/music/files/{file_id}/names", dependencies=[Depends(require_host)])
async def name_candidates(
    file_id: int,
    root: Root,
    library: Library,
    client: LookupClient,
    settings: Annotated[Settings, Depends(get_settings)],
    stored: SettingsDep,
) -> NameCandidates:
    folder = _need_root(root)
    index, file = await _file(library, file_id)
    item = await name_item(index, folder, file)
    key, _ = await secret_and_source(stored, ACOUSTID_KEY, "ACOUSTID_KEY")
    online = bool(key) and settings.enrich_online
    failed = False
    try:
        found = await find_name_candidates(item, inside(folder, file.root_path), client, key=key)
    except LookupFailedError:
        failed = True
        found = context_candidates(item)  # what the folder gives, without the lookups
    except OutsideFolderError as err:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not a path inside the music folder") from err
    return NameCandidates(
        candidates=[
            CandidateOut(title=c.title, artist=c.artist, source=c.source, score=round(c.score, 2), length=c.length)
            for c in found
        ],
        online=online,
        lookup_failed=failed,
        can_rename=await renaming_allowed(stored) and _can_write(folder, file, settings),
    )


def _refused(err: RenameError | FileNotFoundError | OutsideFolderError) -> HTTPException:
    if isinstance(err, ReadOnlyError):
        return HTTPException(status.HTTP_409_CONFLICT, READ_ONLY)
    if isinstance(err, ClashError):
        return HTTPException(status.HTTP_409_CONFLICT, "A file with that name is already in the folder")
    if isinstance(err, InvalidNameError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "That name leaves nothing to call the file")
    if isinstance(err, FileNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "The file is no longer in the music folder")
    return HTTPException(status.HTTP_400_BAD_REQUEST, "Not a path inside the music folder")


def _rename(folder: Path, file: IndexedFile, new_filename: str, *, exact: bool = False) -> str:
    """Rename the file on disk; its new path in the music root. A refusal becomes the HTTP error that says why."""
    try:
        return rename_in_folder(folder, file.root_path, new_filename, exact=exact)
    except (RenameError, FileNotFoundError, OutsideFolderError) as err:
        raise _refused(err) from err


def _renamed_path(file: IndexedFile, new_root_path: str) -> str:
    """The new path of ``file`` in its folder, given its new path in the music root."""
    return posixpath.join(posixpath.dirname(file.path), posixpath.basename(new_root_path))


@router.post("/api/v1/music/files/{file_id}/name")
async def choose_name(
    file_id: int,
    body: ChosenName,
    root: Root,
    library: Library,
    settings: Annotated[Settings, Depends(get_settings)],
    stored: SettingsDep,
    actor: Annotated[Actor, Depends(require_host)],
    audit: Annotated[HostAudit | None, Depends(get_host_audit)],
) -> FileOut:
    folder = _need_root(root)
    index, file = await _file(library, file_id)
    new_path: str | None = None
    if body.rename:
        await _require_renaming(folder, file, settings, stored)
        try:
            new_filename = filename_for(file.path, body.artist, body.title)
        except InvalidNameError as err:
            raise _refused(err) from err
        new_root_path = _rename(folder, file, new_filename)
        new_path = _renamed_path(file, new_root_path)
        await log_host_action(audit, actor, "rename file", f"{file.root_path} -> {new_root_path}")
    await index.set_name(file_id, body.title, body.artist)
    if new_path is not None:
        await index.rename_file(file_id, new_path, file.path)
    return FileOut.of((await index.files([file_id]))[0])


@router.post("/api/v1/music/files/{file_id}/name/undo")
async def undo_rename(
    file_id: int,
    root: Root,
    library: Library,
    settings: Annotated[Settings, Depends(get_settings)],
    stored: SettingsDep,
    actor: Annotated[Actor, Depends(require_host)],
    audit: Annotated[HostAudit | None, Depends(get_host_audit)],
) -> FileOut:
    folder = _need_root(root)
    index, file = await _file(library, file_id)
    if file.renamed_from is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This file was not renamed by the game, so there is nothing to undo")
    await _require_renaming(folder, file, settings, stored)
    old_root_path = _rename(folder, file, posixpath.basename(file.renamed_from), exact=True)
    await index.rename_file(file_id, _renamed_path(file, old_root_path), None)
    await log_host_action(audit, actor, "undo rename", f"{file.root_path} -> {old_root_path}")
    return FileOut.of((await index.files([file_id]))[0])
