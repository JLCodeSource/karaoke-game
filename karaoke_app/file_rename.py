"""Renaming a song file on disk, inside its own folder, never over another file.

This is the one place the game changes the music library: a host asks for it, and the folder must be mounted
read-write (docs/storage.md). The new name is a bare file name made safe for every file system, so it can only ever
land in the folder the file is already in.
"""

import errno
import os
import re
from pathlib import Path

from music_scan import OutsideFolderError

MAX_STEM = 150  # characters; leaves room for the extension under a 255-byte limit
_UNSAFE = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')
_SPACES = re.compile(r"\s+")
_NO_HARD_LINKS = (errno.ENOTSUP, errno.EXDEV, errno.EMLINK, errno.ENOSYS, errno.EPERM)  # a share that cannot link
_READ_ONLY = (errno.EROFS, errno.EACCES)


class RenameError(Exception):
    """A rename that was refused; nothing changed on disk."""


class ReadOnlyError(RenameError):
    """The music folder is mounted read-only."""


class ClashError(RenameError):
    """A file with the new name is already there."""


class InvalidNameError(RenameError):
    """The new name is empty once it is made safe."""


def sanitise_stem(text: str) -> str:
    """A file name's stem without the characters some file system refuses, whitespace collapsed, no leading or
    trailing dots or spaces, at most ``MAX_STEM`` characters."""
    cleaned = _SPACES.sub(" ", _UNSAFE.sub("", text)).strip(" .")
    return cleaned[:MAX_STEM].strip(" .")


def filename_for(old_filename: str, artist: str, title: str) -> str:
    """ "Artist - Title" with the old file's extension."""
    clean_title = sanitise_stem(title)
    if not clean_title:
        raise InvalidNameError(title)
    clean_artist = sanitise_stem(artist)
    stem = f"{clean_artist} - {clean_title}" if clean_artist else clean_title
    return stem + os.path.splitext(old_filename)[1]


def _bare_filename(name: str, *, exact: bool) -> str:
    """The last part of ``name`` with its stem made safe and its extension kept (as it is, when ``exact``)."""
    last = name.replace("\\", "/").rsplit("/", 1)[-1]
    if exact:
        if last in ("", ".", "..") or "\0" in last:
            raise InvalidNameError(name)
        return last
    stem, extension = os.path.splitext(last)
    stem = sanitise_stem(stem)
    if not stem:
        raise InvalidNameError(name)
    return stem + extension


def _taken(directory: str, source: str, filename: str) -> bool:
    """Whether a different file in the folder has this name, in any letter case (case-folding systems)."""
    wanted = filename.casefold()
    return any(name.casefold() == wanted and os.path.join(directory, name) != source for name in os.listdir(directory))


def _move(base: str, source: str, target: str, filename: str) -> None:
    try:
        try:
            os.link(source, target)  # fails if the target exists: nothing is ever overwritten
        except FileExistsError as err:
            raise ClashError(filename) from err
        except OSError as err:
            if err.errno in _READ_ONLY or err.errno not in _NO_HARD_LINKS:
                raise
            os.rename(source, target)  # no hard links here (a network share): the name was checked just before
        else:
            os.unlink(source)
    except OSError as err:
        if err.errno in _READ_ONLY:
            raise ReadOnlyError(base) from err
        raise


def rename_in_folder(root: Path, relative: str, new_filename: str, *, exact: bool = False) -> str:
    """Rename the file at ``relative`` (inside ``root``) to ``new_filename`` in the same folder; the new relative path.

    Only the last part of ``new_filename`` counts, and it is made safe unless ``exact`` (for putting back a name the
    file had on disk). OutsideFolderError for a path that leaves the folder,
    FileNotFoundError for a file that is not there, ClashError when the name is taken, ReadOnlyError when the folder
    cannot be written. The file is never overwritten: it is hard-linked to its new name (which fails if the name
    exists) and then the old name is removed.
    """
    base = os.path.realpath(root)
    source = os.path.realpath(os.path.join(base, relative))
    if not relative or not source.startswith(base + os.sep):
        raise OutsideFolderError(relative)
    if not os.path.isfile(source):
        raise FileNotFoundError(relative)
    filename = _bare_filename(new_filename, exact=exact)
    target = os.path.realpath(os.path.join(os.path.dirname(source), filename))
    if not target.startswith(base + os.sep) or os.path.dirname(target) != os.path.dirname(source):
        raise OutsideFolderError(filename)
    if _taken(os.path.dirname(source), source, filename):
        raise ClashError(filename)
    _move(base, source, target, filename)
    return os.path.relpath(target, base).replace(os.sep, "/")
