"""Quality ratings of separated stems: one row per judgement, kept in Postgres (real server; the signed-in player rates)."""

import asyncio
import importlib
import secrets
import uuid
from collections.abc import Iterator

import asyncpg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from catalog import Catalog, SongDoc
from db import make_engine, make_sessions

PASSWORD = secrets.token_urlsafe(16)  # a fresh one each run: nothing secret in the source
URL = "/api/v1/ratings"
ARTIST = "The Invented Band feat. Someone Else"
TITLE = "Paper Lanterns (Live at the Imaginary Hall, 2019 Remaster)"


def rating(song: str, **changes: object) -> dict[str, object]:
    body: dict[str, object] = {
        "song_id": song,
        "artist": ARTIST,
        "title": TITLE,
        "excerpt_start": 62.5,
        "excerpt_duration": 20.0,
        "option": "melband",
        "stem": "vocals",
        "score": 4,
    }
    return body | changes


@pytest.fixture
def song_id(database_url: str) -> str:
    song = str(uuid.uuid4())

    async def seed() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE songs, players, ratings CASCADE"))
        await Catalog(make_sessions(engine)).add(song, SongDoc(title=TITLE, artist=ARTIST), status="completed")
        await engine.dispose()

    asyncio.run(seed())
    return song


@pytest.fixture
def api(song_id: str, database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    del song_id  # the song is seeded (and the tables emptied) before the app starts
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(importlib.import_module("main").app, base_url="http://game.test") as client:
        assert client.post("/api/v1/players", json={"name": "ann", "password": PASSWORD}).status_code == 201
        yield client


def test_a_rating_is_kept_with_everything_about_the_judgement(api: TestClient, song_id: str) -> None:
    made = api.post(URL, json=rating(song_id, note="faint hi-hat bleed"))
    assert made.status_code == 201
    listed = api.get(URL).json()["ratings"]
    assert len(listed) == 1
    assert listed[0] | {"rating_id": None, "created_at": None} == {
        "rating_id": None,
        "created_at": None,
        "song_id": song_id,
        "artist": ARTIST,
        "title": TITLE,
        "excerpt_start": 62.5,
        "excerpt_duration": 20.0,
        "option": "melband",
        "stem": "vocals",
        "score": 4,
        "note": "faint hi-hat bleed",
    }
    assert listed[0]["rating_id"] == made.json()["rating_id"]
    assert listed[0]["created_at"]


def test_the_note_is_optional(api: TestClient, song_id: str) -> None:
    assert api.post(URL, json=rating(song_id, stem="backing", option="supplied")).status_code == 201
    assert api.get(URL).json()["ratings"][0]["note"] is None


@pytest.mark.parametrize(
    "changes",
    [
        {"score": 0},
        {"score": 6},
        {"score": 3.5},
        {"stem": "drums"},
        {"option": "no-such-model"},
        {"song_id": "not-a-uuid"},
        {"artist": ""},
        {"title": ""},
        {"excerpt_start": -1},
        {"excerpt_duration": 0},
        {"excerpt_duration": 601},
        {"note": "x" * 2001},
    ],
)
def test_a_judgement_that_makes_no_sense_is_refused(api: TestClient, song_id: str, changes: dict[str, object]) -> None:
    assert api.post(URL, json=rating(song_id, **changes)).status_code == 422
    assert api.get(URL).json() == {"ratings": []}


def test_rating_needs_a_signed_in_player_from_this_site(api: TestClient, song_id: str) -> None:
    assert api.post(URL, json=rating(song_id), headers={"Origin": "http://evil.test"}).status_code == 403
    api.cookies.clear()
    assert api.post(URL, json=rating(song_id)).status_code == 401
    assert api.get(URL).status_code == 401


def test_list_is_newest_first_and_filters_narrow_it(api: TestClient, song_id: str) -> None:
    other = str(uuid.uuid4())  # not in the catalog: a rating does not need the song to be there
    for body in (
        rating(song_id, option="fast", score=2),
        rating(song_id, option="melband", stem="backing", score=5),
        rating(other, option="melband", score=3),
    ):
        assert api.post(URL, json=body).status_code == 201

    def scores(**params: str | int) -> list[int]:
        return [r["score"] for r in api.get(URL, params=params).json()["ratings"]]

    assert scores() == [3, 5, 2]
    assert scores(limit=2) == [3, 5]
    assert scores(song_id=song_id) == [5, 2]
    assert scores(option="melband") == [3, 5]
    assert scores(stem="backing") == [5]
    assert scores(song_id=song_id, option="melband", stem="vocals") == []
    assert api.get(URL, params={"limit": 0}).status_code == 422
    assert api.get(URL, params={"stem": "drums"}).status_code == 422


def test_ratings_outlive_the_song(api: TestClient, song_id: str, database_url: str) -> None:
    assert api.post(URL, json=rating(song_id)).status_code == 201

    async def drop_song() -> None:
        engine = make_engine(database_url)
        await Catalog(make_sessions(engine)).delete(song_id)
        await engine.dispose()

    asyncio.run(drop_song())
    kept = api.get(URL).json()["ratings"]
    assert [(r["song_id"], r["artist"], r["title"]) for r in kept] == [(song_id, ARTIST, TITLE)]


@pytest.mark.parametrize(
    ("column", "value"), [("score", 9), ("stem", "drums"), ("excerpt_duration", 0), ("excerpt_start", -1)]
)
def test_the_database_itself_refuses_nonsense(api: TestClient, database_url: str, column: str, value: object) -> None:
    del api  # only here so the schema is up to date
    values = {
        "song_id": uuid.uuid4(),
        "artist": "a",
        "title": "t",
        "excerpt_start": 0.0,
        "excerpt_duration": 10.0,
        "option": "fast",
        "stem": "vocals",
        "score": 3,
    } | {column: value}
    names = ", ".join(values)
    marks = ", ".join(f"${n}" for n in range(1, len(values) + 1))
    sql = f"INSERT INTO ratings (rating_id, {names}) VALUES (gen_random_uuid(), {marks})"  # noqa: S608 - only bound values vary

    async def insert() -> None:
        conn = await asyncpg.connect(make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False))
        try:
            await conn.execute(sql, *values.values())
        finally:
            await conn.close()

    with pytest.raises(asyncpg.CheckViolationError):
        asyncio.run(insert())


def test_without_the_database_ratings_are_unavailable() -> None:
    app = FastAPI()
    app.include_router(importlib.import_module("ratings_routes").router)
    app.dependency_overrides[importlib.import_module("players_routes").current_player] = lambda: None
    refused = TestClient(app).get(URL)
    assert refused.status_code == 503
    assert "catalog database" in refused.json()["detail"]
