"""Characterisation: the scores routes' size limit and the missing database, with a real Postgres."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
BIG = {"notes": ["x" * 100] * 250}  # more than 20,000 characters once written out


@pytest.fixture
def song_id(database_url: str) -> str:
    song = str(uuid.uuid4())

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players CASCADE"))
        await Catalog(make_sessions(engine)).add(song, SongDoc(title="Paper Lanterns"), status="completed")
        await engine.dispose()

    asyncio.run(seed())
    return song


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        yield client


def test_huge_details_are_refused_for_players_and_guests(api: TestClient, song_id: str) -> None:
    api.post("/api/v1/players", json={"name": "Ann", "password": PASSWORD})
    player = api.post("/api/v1/performances", json={"song_id": song_id, "score": 50, "details": BIG})
    guest = api.post("/api/v1/guest-performances", json={"song_id": song_id, "score": 50, "name": "Dee", "details": BIG})
    assert [(r.status_code, r.json()["detail"]) for r in (player, guest)] == [(422, "details too large")] * 2


def test_without_the_database_scores_are_unavailable(client: TestClient) -> None:
    refused = client.post("/api/v1/guest-performances", json={"song_id": "a" * 8, "score": 5, "name": "Dee"})
    assert refused.status_code == 503
    assert "catalog database" in refused.json()["detail"]
