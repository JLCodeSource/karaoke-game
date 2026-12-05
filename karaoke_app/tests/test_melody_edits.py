"""Correcting a song's melody: an edited copy is saved beside the original, served to the player, and can be reverted."""

import pytest
import pytest_asyncio
from conftest import AUTH
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish

from shared.config import MELODY_BUCKET
from store import SongStore

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest
ORIGINAL = [{"pitch": 60, "start": 1.0, "duration": 0.5}, {"pitch": 84, "start": 2.0, "duration": 0.1}]
FIXED = [{"pitch": 60, "start": 1.0, "duration": 0.5}]


@pytest_asyncio.fixture
async def song(store: SongStore, storage: FakeStorage, song_id: str) -> str:
    await add_song(store, song_id)
    await finish(storage, song_id, ORIGINAL)
    return song_id


@pytest.mark.asyncio
async def test_saving_an_edit_changes_what_the_player_gets_and_keeps_the_original(
    client: TestClient, storage: FakeStorage, song: str
) -> None:
    path = f"/api/v1/songs/{song}/melody"
    assert client.get(path).json() == {"original": ORIGINAL, "edited": None}
    assert client.get(f"/songs/{song}").json()["melody_edited"] is False

    assert client.put(path, json={"notes": FIXED}).status_code == 401
    saved = client.put(path, json={"notes": FIXED}, headers=HEADERS)
    assert (saved.status_code, saved.json()) == (200, {"notes": 1})

    played = client.get(f"/songs/{song}").json()
    assert (played["melody_notes"], played["melody_edited"]) == (FIXED, True)
    assert client.get(path).json() == {"original": ORIGINAL, "edited": FIXED}
    assert (MELODY_BUCKET, f"{song}.json") in storage.objects, "the original stays"


@pytest.mark.asyncio
async def test_reverting_goes_back_to_the_original(client: TestClient, song: str) -> None:
    path = f"/api/v1/songs/{song}/melody"
    client.put(path, json={"notes": FIXED}, headers=HEADERS)
    assert client.delete(path).status_code == 401
    assert client.delete(path, headers=HEADERS).status_code == 204
    assert client.get(f"/songs/{song}").json()["melody_notes"] == ORIGINAL
    assert client.delete(path, headers=HEADERS).status_code == 204, "reverting twice is fine"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "notes",
    [
        [{"pitch": 200, "start": 1, "duration": 1}],
        [{"pitch": 60, "start": -1, "duration": 1}],
        [{"pitch": 60, "start": 1, "duration": 0}],
        [{"pitch": 60, "start": 1, "duration": 99}],
    ],
)
async def test_impossible_notes_are_422(client: TestClient, song: str, notes: list[dict[str, float]]) -> None:
    assert client.put(f"/api/v1/songs/{song}/melody", json={"notes": notes}, headers=HEADERS).status_code == 422


@pytest.mark.asyncio
async def test_notes_are_kept_in_time_order(client: TestClient, song: str) -> None:
    jumbled = [{"pitch": 62, "start": 3.0, "duration": 0.5}, {"pitch": 60, "start": 1.0, "duration": 0.5}]
    client.put(f"/api/v1/songs/{song}/melody", json={"notes": jumbled}, headers=HEADERS)
    assert [n["start"] for n in client.get(f"/songs/{song}").json()["melody_notes"]] == [1.0, 3.0]


def test_unknown_songs(client: TestClient, song_id: str) -> None:
    assert client.get(f"/api/v1/songs/{song_id}/melody").status_code == 404
    assert client.put(f"/api/v1/songs/{song_id}/melody", json={"notes": FIXED}, headers=HEADERS).status_code == 404
