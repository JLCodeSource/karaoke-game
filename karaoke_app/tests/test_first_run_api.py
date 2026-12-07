"""GET /api/v1/first-run: three booleans the first-run guide reads (is there a host, is music mounted, are folders chosen)."""

import asyncio
import secrets
from pathlib import Path

import pyotp
import pytest
from conftest import HOST_SESSION
from fastapi.testclient import TestClient
from sqlalchemy import text

from db import make_engine, make_sessions
from players import Accounts

FIRST_RUN = "/api/v1/first-run"
PASSWORD = secrets.token_urlsafe(16)


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "music"
    (base / "Invented Band").mkdir(parents=True)
    monkeypatch.setenv("MUSIC_ROOT", str(base))
    return base


@pytest.fixture
def database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    async def empty() -> None:
        engine = make_engine(database_url)
        try:
            async with engine.begin() as conn:
                await conn.execute(text("TRUNCATE music_folders, players, songs CASCADE"))
        finally:
            await engine.dispose()

    asyncio.run(empty())
    monkeypatch.setenv("DATABASE_URL", database_url)
    return database_url


def make_host(database_url: str) -> None:
    async def run() -> None:
        engine = make_engine(database_url)
        try:
            accounts = Accounts(make_sessions(engine))
            player = await accounts.register("Ann", PASSWORD)
            secret, _ = await accounts.start_totp(player.player_id, "Ann")
            assert await accounts.confirm_totp(player.player_id, pyotp.TOTP(secret).now())
            await accounts.make_host("Ann")
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_fresh_install_has_no_host_and_no_folders_but_a_mounted_root(root: Path, database: str, client: TestClient) -> None:
    del root, database
    assert client.get(FIRST_RUN).json() == {"host_exists": False, "music_mounted": True, "folders_chosen": False}


def test_it_is_open_to_a_visitor_and_says_nothing_but_booleans(root: Path, database: str, client: TestClient) -> None:
    del root, database
    answer = client.get(FIRST_RUN)
    assert answer.status_code == 200
    assert all(isinstance(value, bool) for value in answer.json().values())


def test_a_host_makes_host_exists_true(root: Path, database: str, client: TestClient) -> None:
    del root
    make_host(database)
    assert client.get(FIRST_RUN).json()["host_exists"] is True


def test_a_chosen_folder_makes_folders_chosen_true(root: Path, database: str, client: TestClient) -> None:
    del root, database
    added = client.post("/api/v1/music/folders", json={"path": "Invented Band"}, headers=HOST_SESSION)
    assert added.status_code == 201
    assert client.get(FIRST_RUN).json()["folders_chosen"] is True


def test_without_a_mounted_root_nothing_is_mounted_or_chosen(
    database: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    del database
    monkeypatch.delenv("MUSIC_ROOT", raising=False)
    assert client.get(FIRST_RUN).json() == {"host_exists": False, "music_mounted": False, "folders_chosen": False}


def test_a_root_path_that_is_not_a_folder_is_not_mounted(
    tmp_path: Path, database: str, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    del database
    monkeypatch.setenv("MUSIC_ROOT", str(tmp_path / "missing"))
    assert client.get(FIRST_RUN).json()["music_mounted"] is False


def test_without_the_catalog_database_everything_is_false(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert client.get(FIRST_RUN).json() == {"host_exists": False, "music_mounted": False, "folders_chosen": False}
