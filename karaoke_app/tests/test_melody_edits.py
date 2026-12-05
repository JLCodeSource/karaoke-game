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
UNEDITED = "original"  # the version of a song's notes while nobody has saved corrections
STALE = "Someone else saved this song's notes after you opened them. Reload to see their changes."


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
    assert client.get(path).json() == {"original": ORIGINAL, "edited": None, "version": UNEDITED}
    assert client.get(f"/songs/{song}").json()["melody_edited"] is False

    assert client.put(path, json={"notes": FIXED}).status_code == 401
    saved = client.put(path, json={"notes": FIXED}, headers=HEADERS)
    assert saved.status_code == 200
    version = saved.json()["version"]
    assert saved.json() == {"notes": 1, "version": version}
    assert version != UNEDITED

    played = client.get(f"/songs/{song}").json()
    assert (played["melody_notes"], played["melody_edited"]) == (FIXED, True)
    assert client.get(path).json() == {"original": ORIGINAL, "edited": FIXED, "version": version}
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


def _version(client: TestClient, song: str) -> str:
    version: str = client.get(f"/api/v1/songs/{song}/melody").json()["version"]
    return version


@pytest.mark.asyncio
async def test_a_save_from_a_page_opened_before_someone_elses_save_is_refused(client: TestClient, song: str) -> None:
    path = f"/api/v1/songs/{song}/melody"
    opened = _version(client, song)  # two hosts open the page
    first = client.put(path, json={"notes": FIXED}, headers={**HEADERS, "If-Match": opened})
    assert first.status_code == 200
    moved = [{"pitch": 61, "start": 1.0, "duration": 0.5}, *ORIGINAL[1:]]
    second = client.put(path, json={"notes": moved}, headers={**HEADERS, "If-Match": opened})
    assert (second.status_code, second.json()) == (412, {"detail": STALE})
    assert client.get(path).json()["edited"] == FIXED, "the first host's save stands"
    again = client.put(path, json={"notes": moved}, headers={**HEADERS, "If-Match": first.json()["version"]})
    assert again.status_code == 200, "a page that has the latest notes saves over them"


@pytest.mark.asyncio
async def test_a_revert_from_a_stale_page_is_refused(client: TestClient, song: str) -> None:
    path = f"/api/v1/songs/{song}/melody"
    opened = _version(client, song)
    saved = client.put(path, json={"notes": FIXED}, headers=HEADERS).json()["version"]
    refused = client.delete(path, headers={**HEADERS, "If-Match": opened})
    assert (refused.status_code, refused.json()) == (412, {"detail": STALE})
    assert client.get(path).json()["edited"] == FIXED
    assert client.delete(path, headers={**HEADERS, "If-Match": saved}).status_code == 204
    assert _version(client, song) == UNEDITED


@pytest.mark.asyncio
async def test_without_if_match_a_save_or_revert_is_not_checked(client: TestClient, song: str) -> None:
    """Scripts and the API key's callers send no version: they keep the old last-write-wins behaviour."""
    path = f"/api/v1/songs/{song}/melody"
    assert client.put(path, json={"notes": FIXED}, headers=HEADERS).status_code == 200
    assert client.put(path, json={"notes": ORIGINAL}, headers=HEADERS).status_code == 200
    assert client.delete(path, headers=HEADERS).status_code == 204


@pytest.mark.asyncio
async def test_the_version_follows_the_notes_not_the_save(client: TestClient, song: str) -> None:
    """The same corrections saved twice are the same version, so a page that saved them is still current."""
    path = f"/api/v1/songs/{song}/melody"
    once = client.put(path, json={"notes": FIXED}, headers=HEADERS).json()["version"]
    twice = client.put(path, json={"notes": FIXED}, headers={**HEADERS, "If-Match": once}).json()["version"]
    assert once == twice == _version(client, song)
