"""Placeholder names in the music index (real Postgres): the "Name unknown" filter, a host's chosen name, a rename."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from music_files import make_wav
from sqlalchemy import text

from db import make_engine, make_sessions
from music_index import scan_folder
from music_library import IndexedFile, MusicLibrary


@pytest_asyncio.fixture
async def library(database_url: str) -> AsyncIterator[MusicLibrary]:
    engine = make_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE music_folders CASCADE"))
    yield MusicLibrary(make_sessions(engine))
    await engine.dispose()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "music"
    make_wav(base / "Disc" / "Track 01.wav", title="Track 01", artist="Unknown Artist")
    make_wav(base / "Disc" / "Track 02.wav", title="Track 02", artist="The Invented Band")
    make_wav(base / "Disc" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band")
    return base


async def scanned(library: MusicLibrary, root: Path) -> int:
    folder = await library.add_folder("Disc", "Disc", "tester")
    await scan_folder(library, root, folder)
    return folder.folder_id


async def titles(library: MusicLibrary, folder_id: int, *, name_unknown: bool | None = None) -> list[str]:
    return sorted(f.title for f in (await library.search(folder_id=folder_id, name_unknown=name_unknown)).files)


async def by_path(library: MusicLibrary, folder_id: int, path: str) -> IndexedFile:
    found = [f for f in (await library.search(folder_id=folder_id)).files if f.path == path]
    assert found, f"no file indexed as {path}"
    return found[0]


@pytest.mark.asyncio
async def test_the_name_unknown_filter_keeps_only_files_with_a_placeholder(library: MusicLibrary, root: Path) -> None:
    folder = await scanned(library, root)
    assert await titles(library, folder, name_unknown=True) == ["Track 01", "Track 02"]
    assert await titles(library, folder, name_unknown=False) == ["Paper Lanterns"]
    assert (await by_path(library, folder, "Track 01.wav")).name_unknown


@pytest.mark.asyncio
async def test_a_chosen_name_replaces_the_placeholder_and_survives_a_rescan(library: MusicLibrary, root: Path) -> None:
    folder = await scanned(library, root)
    file = await by_path(library, folder, "Track 01.wav")
    await library.set_name(file.file_id, "Blue Harbour", "The Paper Lanterns")
    chosen = await by_path(library, folder, "Track 01.wav")
    assert (chosen.title, chosen.artist, chosen.name_unknown) == ("Blue Harbour", "The Paper Lanterns", False)
    assert await titles(library, folder, name_unknown=True) == ["Track 02"]

    make_wav(root / "Disc" / "Track 01.wav", title="Track 01", artist="Unknown Artist", seconds=3.0)  # the file changes
    [info] = await library.folders()
    await scan_folder(library, root, info)
    again = await by_path(library, folder, "Track 01.wav")
    assert (again.title, again.artist, again.name_unknown) == ("Blue Harbour", "The Paper Lanterns", False)


@pytest.mark.asyncio
async def test_a_renamed_file_keeps_its_row_under_the_new_name_and_remembers_the_old_one(
    library: MusicLibrary, root: Path
) -> None:
    folder = await scanned(library, root)
    file = await by_path(library, folder, "Track 01.wav")
    await library.rename_file(file.file_id, "Blue Harbour.wav", "Track 01.wav")
    renamed = await by_path(library, folder, "Blue Harbour.wav")
    assert (renamed.file_id, renamed.renamed_from) == (file.file_id, "Track 01.wav")
    await library.rename_file(file.file_id, "Track 01.wav", None)
    back = await by_path(library, folder, "Track 01.wav")
    assert (back.file_id, back.renamed_from) == (file.file_id, None)
