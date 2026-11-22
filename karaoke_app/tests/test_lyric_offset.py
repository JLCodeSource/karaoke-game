"""Per-song lyric offset: stored in the catalog, sent with the song data, set with the API key."""

import importlib

import pytest
from conftest import API_KEY
from fakes import FakeCatalog, FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish, override

from catalog import SongDoc
from store import SongStore

HEADERS = {"X-API-Key": API_KEY}


@pytest.fixture
def catalog(client: TestClient) -> FakeCatalog:
    fake = FakeCatalog()
    deps = importlib.import_module("deps")
    override(client, deps.get_catalog, fake)
    return fake


@pytest.mark.asyncio
async def test_offset_is_set_and_sent_with_the_song(
    client: TestClient,
    catalog: FakeCatalog,
    store: SongStore,
    storage: FakeStorage,
    song_id: str,
    melody_notes: list[dict[str, float]],
) -> None:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes)
    await catalog.add(song_id, SongDoc(title="Test Tune"))
    assert client.get(f"/songs/{song_id}").json()["lyric_offset"] == 0.0

    path = f"/api/v1/songs/{song_id}/lyric-offset"
    assert client.put(path, json={"seconds": 1.5}).status_code == 401
    response = client.put(path, json={"seconds": -1.23456}, headers=HEADERS)
    assert (response.status_code, response.json()) == (200, {"seconds": -1.235})
    assert client.get(f"/songs/{song_id}").json()["lyric_offset"] == -1.235


@pytest.mark.usefixtures("catalog")
@pytest.mark.parametrize("seconds", [31, -31, "soon"])
def test_out_of_range_offsets_are_422(client: TestClient, song_id: str, seconds: object) -> None:
    assert client.put(f"/api/v1/songs/{song_id}/lyric-offset", json={"seconds": seconds}, headers=HEADERS).status_code == 422


@pytest.mark.usefixtures("catalog")
def test_unknown_song_is_404(client: TestClient, song_id: str) -> None:
    assert client.put(f"/api/v1/songs/{song_id}/lyric-offset", json={"seconds": 1}, headers=HEADERS).status_code == 404


def test_needs_the_catalog(client: TestClient, song_id: str) -> None:
    assert client.put(f"/api/v1/songs/{song_id}/lyric-offset", json={"seconds": 1}, headers=HEADERS).status_code == 503


@pytest.mark.asyncio
async def test_without_the_catalog_the_offset_is_zero(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes)
    assert client.get(f"/songs/{song_id}").json()["lyric_offset"] == 0.0
