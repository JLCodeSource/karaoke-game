"""Scores on the server: record, the song's board, a player's history (real Postgres; skipped without it)."""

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


@pytest.fixture
def song_ids(database_url: str) -> list[str]:
    ids = [str(uuid.uuid4()), str(uuid.uuid4())]

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players CASCADE"))
        catalog = Catalog(make_sessions(engine))
        for song_id, title in zip(ids, ("Paper Lanterns", "Quiet Orbit"), strict=True):
            await catalog.add(song_id, SongDoc(title=title, artist="The Invented Band"), status="completed")
        await engine.dispose()

    asyncio.run(seed())
    return ids


@pytest.fixture
def api(database_url: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    request.getfixturevalue("song_ids")  # the songs must exist before scores can refer to them
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        yield client


def as_player(api: TestClient, name: str) -> None:
    api.cookies.clear()
    api.post("/api/v1/players", json={"name": name, "password": PASSWORD})


def test_results_rank_on_the_board_and_personal_bests(api: TestClient, song_ids: list[str]) -> None:
    lanterns = song_ids[0]
    as_player(api, "Ann")
    first = api.post("/api/v1/performances", json={"song_id": lanterns, "score": 70, "details": {"counts": {"perfect": 3}}})
    assert first.status_code == 201
    assert (first.json()["rank"], first.json()["personal_best"]) == (1, True)
    assert api.post("/api/v1/performances", json={"song_id": lanterns, "score": 60}).json()["personal_best"] is False
    as_player(api, "Bob")
    bob = api.post("/api/v1/performances", json={"song_id": lanterns, "score": 85}).json()
    assert (bob["rank"], bob["personal_best"]) == (1, True)
    as_player(api, "Cat")
    assert api.post("/api/v1/performances", json={"song_id": lanterns, "score": 75}).json()["rank"] == 2

    board = api.get(f"/api/v1/songs/{lanterns}/leaderboard").json()["entries"]
    assert [(e["name"], e["score"]) for e in board] == [("Bob", 85), ("Cat", 75), ("Ann", 70)], "each player's best once"
    assert api.get(f"/api/v1/songs/{song_ids[1]}/leaderboard").json() == {"entries": []}


def test_my_history_newest_first(api: TestClient, song_ids: list[str]) -> None:
    as_player(api, "Ann")
    api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 50})
    api.post("/api/v1/performances", json={"song_id": song_ids[1], "score": 90, "details": {"key": -2}})
    mine = api.get("/api/v1/me/performances").json()["performances"]
    assert [(p["title"], p["score"]) for p in mine] == [("Quiet Orbit", 90), ("Paper Lanterns", 50)]
    assert mine[0]["details"] == {"key": -2}
    as_player(api, "Bob")
    assert api.get("/api/v1/me/performances").json() == {"performances": []}, "only your own"


def test_refusals(api: TestClient, song_ids: list[str]) -> None:
    assert api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 50}).status_code == 401
    as_player(api, "Ann")
    assert api.post("/api/v1/performances", json={"song_id": song_ids[0], "score": 101}).status_code == 422
    assert api.post("/api/v1/performances", json={"song_id": str(uuid.uuid4()), "score": 50}).status_code == 404
    assert api.get("/api/v1/songs/not-a-song/leaderboard").status_code == 404
    other_site = api.post(
        "/api/v1/performances", json={"song_id": song_ids[0], "score": 50}, headers={"Origin": "https://evil.example"}
    )
    assert other_site.status_code == 403
