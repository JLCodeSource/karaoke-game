"""Renaming a song file on disk, inside its own folder, never over another file."""

from pathlib import Path


class RenameError(Exception):
    """A rename that was refused; nothing changed on disk."""


class ReadOnlyError(RenameError):
    """The music folder is mounted read-only."""


class ClashError(RenameError):
    """A file with the new name is already there."""


class InvalidNameError(RenameError):
    """The new name is empty once it is made safe."""


def sanitise_stem(text: str) -> str:
    del text
    return ""


def filename_for(old_filename: str, artist: str, title: str) -> str:
    del old_filename, artist, title
    return ""


def rename_in_folder(root: Path, relative: str, new_filename: str) -> str:
    """Rename the file at ``relative`` (inside ``root``) to ``new_filename`` in the same folder; the new relative path."""
    del root, new_filename
    return relative
