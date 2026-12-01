"""GET /api/v1/songs from the catalog: filters, sorting, paging and the total count (real Postgres)."""

import asyncio
import importlib
import uuid
from datetime import UTC, datetime, timedelta

import httpx2
import pytest
from fastapi.testclient import TestClient

from catalog import Catalog, SongDoc, SongStatus
from db import make_engine, make_sessions

SONGS: list[tuple[str, str, SongStatus, str | None]] = [
    ("Paper Lanterns", "The Invented Band", "completed", "ref:lanterns"),
    ("Glass Harbour", "The Invented Band", "processing", None),
    ("Quiet Orbit", "Night Choir", "completed", None),
]


@pytest.fixture
def client_with_songs(database_url: str, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> TestClient:
    request.getfixturevalue("minio_storage")  # the app opens its store on it

    async def seed() -> None:
        engine = make_engine(database_url)
        catalog = Catalog(make_sessions(engine))
        now = datetime.now(UTC)
        for age, (title, artist, status, ref) in enumerate(SONGS):
            await catalog.add(
                uuid.uuid4(),
                SongDoc(
                    title=title,
                    artist=artist,
                    has_lyrics=age == 0,
                    has_cover=age == 0,
                    difficulty={"stars": 3} if age == 0 else None,
                ),
                status=status,
                source_ref=ref,
                created_at=now - timedelta(minutes=age),
            )
        await engine.dispose()

    async def wipe() -> None:
        engine = make_engine(database_url)
        async with engine.begin() as conn:
            from sqlalchemy import text

            await conn.execute(text("TRUNCATE songs CASCADE"))
        await engine.dispose()

    asyncio.run(wipe())
    asyncio.run(seed())
    monkeypatch.setenv("DATABASE_URL", database_url)
    return TestClient(importlib.import_module("main").app)


def titles(response: httpx2.Response) -> list[str]:
    assert response.status_code == 200
    return [s["title"] for s in response.json()]


def test_lists_newest_first_with_the_total(client_with_songs: TestClient) -> None:
    with client_with_songs as client:
        response = client.get("/api/v1/songs")
    assert titles(response) == ["Paper Lanterns", "Glass Harbour", "Quiet Orbit"]
    assert response.headers["X-Total-Count"] == "3"
    first = response.json()[0]
    assert (first["source_ref"], first["has_lyrics"], first["status"]) == ("ref:lanterns", True, "completed")
    assert first["difficulty"] == {"stars": 3}
    assert response.json()[1]["difficulty"] is None


def test_filters_sort_and_page(client_with_songs: TestClient) -> None:
    with client_with_songs as client:
        assert titles(client.get("/api/v1/songs", params={"q": "invented", "sort": "title"})) == [
            "Glass Harbour",
            "Paper Lanterns",
        ]
        assert titles(client.get("/api/v1/songs", params={"artist": "choir"})) == ["Quiet Orbit"]
        assert titles(client.get("/api/v1/songs", params={"status": "processing"})) == ["Glass Harbour"]
        assert titles(client.get("/api/v1/songs", params={"source_ref": "ref:lanterns"})) == ["Paper Lanterns"]
        page = client.get("/api/v1/songs", params={"sort": "title", "limit": 1, "offset": 2})
        assert (titles(page), page.headers["X-Total-Count"]) == (["Quiet Orbit"], "3")


@pytest.mark.parametrize(
    "params", [{"status": "dancing"}, {"sort": "loudest"}, {"limit": 0}, {"limit": 500}, {"offset": -1}, {"source_ref": "a b"}]
)
def test_bad_parameters_are_422(client_with_songs: TestClient, params: dict[str, str]) -> None:
    with client_with_songs as client:
        assert client.get("/api/v1/songs", params=params).status_code == 422


def test_the_list_says_which_songs_have_a_cover(client_with_songs: TestClient) -> None:
    listed = {s["title"]: s["has_cover"] for s in client_with_songs.get("/api/v1/songs").json()}
    assert listed == {"Paper Lanterns": True, "Glass Harbour": False, "Quiet Orbit": False}
