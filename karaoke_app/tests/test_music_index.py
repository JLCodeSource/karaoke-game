"""The music index in Postgres (real server): folders, an incremental background-style scan, and the filtered listing."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from music_files import make_flac, make_wav
from sqlalchemy import text

from db import make_engine, make_sessions
from lyrics_jobs import BackfillJob
from music_index import ScanCounts, scan_all, scan_folder
from music_library import FolderExistsError, MusicLibrary
from music_scan import OutsideFolderError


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
    make_wav(base / "Invented Band" / "lanterns.wav", title="Paper Lanterns", artist="The Invented Band", seconds=2.0)
    make_flac(base / "Invented Band" / "orbit.flac", title="Quiet Orbit", artist="Night Choir", lyrics="[00:01.00]round")
    make_wav(base / "Jazz" / "harbour.wav", title="Glass Harbour", plain_lyrics="slow words", seconds=2.0)
    return base


@pytest.mark.asyncio
async def test_a_scan_indexes_what_the_files_carry(library: MusicLibrary, root: Path) -> None:
    folder = await library.add_folder("Invented Band", "Band", "tester")
    counts = await scan_folder(library, root, folder)
    assert counts == ScanCounts(added=2, updated=0, unchanged=0, removed=0)
    page = await library.search(folder_id=folder.folder_id)
    assert [(f.path, f.title, f.lyrics_found, f.lyrics_kind) for f in page.files] == [
        ("orbit.flac", "Quiet Orbit", True, "synced"),
        ("lanterns.wav", "Paper Lanterns", False, None),
    ], "sorted by artist: Night Choir before The Invented Band"
    assert page.files[1].artist == "The Invented Band"
    assert (page.files[1].has_word_timing, page.files[1].has_pitch) == (False, False)
    assert page.files[1].song_id is None
    [listed] = await library.folders()
    assert (listed.scan_status, listed.file_count, listed.last_scan_at is not None) == ("done", 2, True)


@pytest.mark.asyncio
async def test_a_rescan_reads_only_what_changed_and_drops_what_went(library: MusicLibrary, root: Path) -> None:
    folder = await library.add_folder("Invented Band", "Band", "tester")
    await scan_folder(library, root, folder)
    assert await scan_folder(library, root, folder) == ScanCounts(added=0, updated=0, unchanged=2, removed=0)
    make_wav(root / "Invented Band" / "lanterns.wav", title="Paper Lanterns (remastered)", seconds=3.0)
    (root / "Invented Band" / "orbit.flac").unlink()
    make_wav(root / "Invented Band" / "new.wav", title="Brand New", seconds=2.0)
    assert await scan_folder(library, root, folder) == ScanCounts(added=1, updated=1, unchanged=0, removed=1)
    page = await library.search(folder_id=folder.folder_id)
    assert [f.title for f in page.files] == ["Paper Lanterns (remastered)", "Brand New"]


@pytest.mark.asyncio
async def test_a_scan_reports_progress_and_never_writes_into_the_folder(library: MusicLibrary, root: Path) -> None:
    folder = await library.add_folder(".", "All", "tester")
    before = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
    seen: list[tuple[int, int]] = []
    await scan_folder(library, root, folder, lambda _counts, done, total: seen.append((done, total)))
    assert seen[-1] == (3, 3)
    assert sorted(str(p.relative_to(root)) for p in root.rglob("*")) == before


@pytest.mark.asyncio
async def test_scan_all_visits_every_folder_with_one_total(library: MusicLibrary, root: Path) -> None:
    await library.add_folder("Invented Band", "Band", "tester")
    await library.add_folder("Jazz", "Jazz", "tester")
    job: BackfillJob[ScanCounts] = BackfillJob(counts=ScanCounts())
    counts = await scan_all(library, root, job.update)
    assert counts == ScanCounts(added=3, updated=0, unchanged=0, removed=0)
    assert (job.processed, job.total) == (3, 3)


@pytest.mark.asyncio
async def test_a_folder_that_leaves_the_root_is_refused_and_marked_failed(library: MusicLibrary, root: Path) -> None:
    folder = await library.add_folder("../elsewhere", "Bad", "tester")
    with pytest.raises(OutsideFolderError):
        await scan_folder(library, root, folder)
    [listed] = await library.folders()
    assert listed.scan_status == "failed"


@pytest.mark.asyncio
async def test_a_missing_folder_fails_the_scan_without_losing_the_index(library: MusicLibrary, root: Path) -> None:
    folder = await library.add_folder("Jazz", "Jazz", "tester")
    await scan_folder(library, root, folder)
    (root / "Jazz" / "harbour.wav").unlink()
    (root / "Jazz").rmdir()
    with pytest.raises(FileNotFoundError):
        await scan_folder(library, root, folder)  # an unmounted drive must not look like an emptied folder
    assert (await library.search(folder_id=folder.folder_id)).total == 1
    assert (await library.folders())[0].scan_status == "failed"


@pytest.mark.asyncio
async def test_the_same_folder_cannot_be_added_twice_and_removing_it_removes_its_files(
    library: MusicLibrary, root: Path
) -> None:
    folder = await library.add_folder("Jazz", "Jazz", "tester")
    with pytest.raises(FolderExistsError):
        await library.add_folder("Jazz", "Again", "tester")
    await scan_folder(library, root, folder)
    assert await library.remove_folder(folder.folder_id) is True
    assert await library.remove_folder(folder.folder_id) is False
    assert (await library.search()).total == 0


@pytest.mark.asyncio
async def test_search_filters_and_pages(library: MusicLibrary, root: Path) -> None:
    await scan_folder(library, root, await library.add_folder(".", "All", "tester"))
    assert (await library.search(q="night CHOIR")).total == 1
    assert (await library.search(q="invented band")).total == 2, "the path counts too"
    assert [f.title for f in (await library.search(has_lyrics=True)).files] == ["Glass Harbour", "Quiet Orbit"]
    assert [f.title for f in (await library.search(has_lyrics=False)).files] == ["Paper Lanterns"]
    page = await library.search(limit=2, offset=2)
    assert (page.total, [f.title for f in page.files]) == (3, ["Paper Lanterns"])


@pytest.mark.asyncio
async def test_sidecar_timing_is_stored_and_filtered(library: MusicLibrary, root: Path) -> None:
    (root / "Jazz" / "harbour.txt").write_text("#TITLE:Glass Harbour\n#BPM:120\n: 0 4 0 Glass\n: 4 4 2 har\nE\n")
    folder = await library.add_folder("Jazz", "Jazz", "tester")
    await scan_folder(library, root, folder)
    [found] = (await library.search()).files
    assert (found.lyrics_found, found.lyrics_source, found.has_word_timing, found.has_pitch) == (
        True,
        "ultrastar file",
        True,
        True,
    )
    assert (await library.search(has_pitch=True)).total == (await library.search(has_word_timing=True)).total == 1
    assert (await library.search(has_pitch=False)).total == 0
