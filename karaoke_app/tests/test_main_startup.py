"""Characterisation of main.py's startup chores: the catch-up on the catalog and finding the player's files."""

import importlib
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from catalog import Catalog
from db import make_engine, make_sessions
from settings import get_settings
from shared.schemas.song_package import SongManifest
from shared.utils.minio import MinioClient
from store import SongStore

main = importlib.import_module("main")


class Chores:
    """Stand-ins for the three startup chores that record which ran, and what was logged."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ran: list[str] = []
        self.failing: set[str] = set()
        self.rated = 0
        self.logged: list[str] = []
        monkeypatch.setattr(main, "backfill", self.chore("backfill"))
        monkeypatch.setattr(main, "rate_unrated", self.chore("rate"))
        monkeypatch.setattr(main, "requeue_stuck", self.chore("requeue"))
        monkeypatch.setattr(main, "get_publisher", lambda: object())
        monkeypatch.setattr(main.logger, "exception", lambda message, *_: self.logged.append(message))
        monkeypatch.setattr(main.logger, "info", lambda message, *args: self.logged.append(message % args))

    def chore(self, name: str) -> Callable[..., Awaitable[int]]:
        async def run(*_: object) -> int:
            self.ran.append(name)
            if name in self.failing:
                msg = f"{name} failed"
                raise RuntimeError(msg)
            return self.rated if name == "rate" else 0

        return run


@pytest.mark.asyncio
@pytest.mark.usefixtures("minio_storage")
async def test_every_chore_runs_and_a_failing_one_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KARAOKE_DISABLE_BACKFILL")
    monkeypatch.delenv("KARAOKE_DISABLE_REQUEUE")
    chores = Chores(monkeypatch)
    chores.rated = 3
    await main.catch_up(object())
    assert chores.ran == ["backfill", "rate", "requeue"]
    assert chores.logged == ["Rated the difficulty of 3 songs"]
    chores.ran.clear()
    chores.logged.clear()
    chores.failing = {"backfill", "rate", "requeue"}
    await main.catch_up(object())
    assert chores.ran == ["backfill", "rate", "requeue"]
    assert chores.logged == [
        "catalog backfill skipped",
        "difficulty ratings skipped",
        "could not queue unfinished songs again",
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("minio_storage")
@pytest.mark.parametrize(
    ("disable", "expected"),
    [("KARAOKE_DISABLE_BACKFILL", ["requeue"]), ("KARAOKE_DISABLE_REQUEUE", ["backfill", "rate"])],
)
async def test_each_chore_can_be_switched_off(monkeypatch: pytest.MonkeyPatch, disable: str, expected: list[str]) -> None:
    monkeypatch.delenv("KARAOKE_DISABLE_BACKFILL")
    monkeypatch.delenv("KARAOKE_DISABLE_REQUEUE")
    monkeypatch.setenv(disable, "1")
    chores = Chores(monkeypatch)
    await main.catch_up(object())
    assert chores.ran == expected


@pytest.mark.asyncio
async def test_with_every_chore_off_storage_is_never_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KARAOKE_DISABLE_BACKFILL", "1")
    monkeypatch.setenv("KARAOKE_DISABLE_REQUEUE", "1")
    monkeypatch.delenv("MINIO_ENDPOINT", raising=False)  # MinioClient would exit without it
    await main.catch_up(object())


@pytest.mark.asyncio
async def test_startup_backfills_a_stored_song_into_the_real_catalog(
    database_url: str, minio_storage: MinioClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real chain: MinIO holds a song with no catalog row, Postgres gets it at startup."""
    monkeypatch.delenv("KARAOKE_DISABLE_BACKFILL")
    store = SongStore(minio_storage, get_settings())
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title="Stored Early"), b"audio", ".mp3")
    engine = make_engine(database_url)
    catalog = Catalog(make_sessions(engine))
    try:
        await main.catch_up(catalog)
        row = await catalog.get(song_id)
        assert row is not None
        assert row.doc.title == "Stored Early"
        await catalog.delete(song_id)
    finally:
        await engine.dispose()


def test_the_player_is_found_from_the_variable_then_next_to_the_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FRONTEND_DIR", str(tmp_path))
    assert main._frontend_dir() == tmp_path  # noqa: SLF001  # the lookup order is what is pinned
    monkeypatch.delenv("FRONTEND_DIR")
    assert main._frontend_dir() == Path(str(main.__file__)).resolve().parent.parent / "frontend"  # noqa: SLF001  # a checkout


def test_without_a_player_directory_nothing_is_served(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("FRONTEND_DIR", raising=False)
    monkeypatch.setattr(main, "__file__", str(tmp_path / "app" / "main.py"))
    assert main._frontend_dir() is None  # noqa: SLF001
