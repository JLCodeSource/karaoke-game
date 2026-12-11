"""Renaming a music file on disk: same folder only, never over another file (file_rename.py)."""

import errno
import os
from pathlib import Path

import pytest

from file_rename import (
    ClashError,
    InvalidNameError,
    ReadOnlyError,
    filename_for,
    rename_in_folder,
    sanitise_stem,
)
from music_scan import OutsideFolderError


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "Album").mkdir()
    (tmp_path / "Album" / "Track 01.mp3").write_bytes(b"audio one")
    (tmp_path / "Album" / "Track 02.mp3").write_bytes(b"audio two")
    return tmp_path


def test_the_new_name_is_artist_dash_title_with_the_old_extension() -> None:
    assert filename_for("Track 01.MP3", "The Paper Lanterns", "Blue Harbour") == "The Paper Lanterns - Blue Harbour.MP3"


def test_a_name_is_made_safe_for_every_file_system() -> None:
    assert sanitise_stem('AC/DC: "Live"?  ') == "ACDC Live"
    assert sanitise_stem("..hidden.") == "hidden"
    assert sanitise_stem("tab\tand\x00nul") == "tabandnul"  # control characters go
    assert len(sanitise_stem("x" * 500)) <= 150


def test_a_name_with_nothing_left_is_refused() -> None:
    with pytest.raises(InvalidNameError):
        filename_for("Track 01.mp3", "///", "???")


def test_the_file_is_renamed_in_its_own_folder(root: Path) -> None:
    assert rename_in_folder(root, "Album/Track 01.mp3", "Blue Harbour.mp3") == "Album/Blue Harbour.mp3"
    assert not (root / "Album" / "Track 01.mp3").exists()
    assert (root / "Album" / "Blue Harbour.mp3").read_bytes() == b"audio one"


def test_a_new_name_cannot_lead_out_of_the_folder(root: Path) -> None:
    renamed = rename_in_folder(root, "Album/Track 01.mp3", "../escape.mp3")
    assert Path(renamed).parent == Path("Album")
    assert not (root / "escape.mp3").exists()


def test_a_path_outside_the_music_folder_is_refused(root: Path) -> None:
    with pytest.raises(OutsideFolderError):
        rename_in_folder(root, "../elsewhere.mp3", "x.mp3")


@pytest.mark.parametrize("taken", ["Blue Harbour.mp3", "blue harbour.MP3"])
def test_an_existing_file_is_never_overwritten(root: Path, taken: str) -> None:
    (root / "Album" / taken).write_bytes(b"someone else's")
    with pytest.raises(ClashError):
        rename_in_folder(root, "Album/Track 01.mp3", "Blue Harbour.mp3")
    assert (root / "Album" / "Track 01.mp3").read_bytes() == b"audio one"
    assert (root / "Album" / taken).read_bytes() == b"someone else's"


def test_a_missing_file_is_refused(root: Path) -> None:
    with pytest.raises(FileNotFoundError):
        rename_in_folder(root, "Album/Nothing.mp3", "x.mp3")


def test_a_read_only_folder_is_reported_as_such(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise OSError(errno.EROFS, "Read-only file system")

    monkeypatch.setattr(os, "link", refuse)
    monkeypatch.setattr(os, "rename", refuse)
    with pytest.raises(ReadOnlyError):
        rename_in_folder(root, "Album/Track 01.mp3", "Blue Harbour.mp3")
    assert (root / "Album" / "Track 01.mp3").exists()


def test_an_exact_name_is_kept_as_it_is_for_putting_a_name_back(root: Path) -> None:
    odd = "Odd: name? (live).mp3"  # legal on Linux, but not a name the game would make
    assert rename_in_folder(root, "Album/Track 01.mp3", odd, exact=True) == f"Album/{odd}"
    assert (root / "Album" / odd).read_bytes() == b"audio one"
    escaped = rename_in_folder(root, f"Album/{odd}", "../back.mp3", exact=True)
    assert escaped == "Album/back.mp3", "even an exact name stays in the folder"


@pytest.mark.parametrize("name", ["", "..", "."])
def test_an_exact_name_that_is_no_file_name_is_refused(root: Path, name: str) -> None:
    with pytest.raises(InvalidNameError):
        rename_in_folder(root, "Album/Track 01.mp3", name, exact=True)


def test_a_new_name_that_is_nothing_once_made_safe_is_refused(root: Path) -> None:
    with pytest.raises(InvalidNameError):
        rename_in_folder(root, "Album/Track 01.mp3", "???.mp3")


def test_a_share_without_hard_links_falls_back_to_a_checked_rename(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_links(*_: object, **__: object) -> None:
        raise OSError(errno.ENOTSUP, "not supported")

    monkeypatch.setattr(os, "link", no_links)
    assert rename_in_folder(root, "Album/Track 01.mp3", "Blue Harbour.mp3") == "Album/Blue Harbour.mp3"
    assert (root / "Album" / "Blue Harbour.mp3").read_bytes() == b"audio one"


def test_any_other_disk_error_is_not_hidden(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> None:
        raise OSError(errno.EIO, "input/output error")

    monkeypatch.setattr(os, "link", broken)
    with pytest.raises(OSError, match="input/output error"):
        rename_in_folder(root, "Album/Track 01.mp3", "Blue Harbour.mp3")
