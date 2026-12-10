"""Correcting a song's lyric lines: a host saves an edited copy beside the original, which is kept."""

import pytest
import pytest_asyncio
from conftest import API_KEY, HOST_SESSION
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish

from shared.config import LYRICS_BUCKET
from shared.schemas.lyric_alignment import AlignedLine, WordTimedLyrics
from shared.schemas.song_package import LyricItem
from store import SongStore

ORIGINAL = [{"text": "La la lah", "start": 1.0, "duration": 2.0}, {"text": "Second line", "start": 3.5, "duration": 2.0}]
FIXED = [{"text": "La la la", "start": 1.0, "duration": 2.0}, {"text": "The second line", "start": 3.5, "duration": 2.5}]


@pytest_asyncio.fixture
async def song(store: SongStore, storage: FakeStorage, song_id: str) -> str:
    await add_song(store, song_id, lyrics=[LyricItem.model_validate(line) for line in ORIGINAL])
    await finish(storage, song_id, [{"pitch": 60, "start": 1.0, "duration": 0.5}])
    return song_id


def test_a_host_saves_edited_lines_and_the_original_is_kept(client: TestClient, storage: FakeStorage, song: str) -> None:
    path = f"/api/v1/songs/{song}/lyric-lines"
    assert client.get(path).json() == {"original": ORIGINAL, "edited": None}

    saved = client.put(path, json={"lines": FIXED}, headers=HOST_SESSION)
    assert (saved.status_code, saved.json()) == (200, {"lines": 2})
    assert client.get(path).json() == {"original": ORIGINAL, "edited": FIXED}
    assert (LYRICS_BUCKET, f"{song}.json") in storage.objects, "the original stays"


def test_no_one_but_a_host_may_save_lines(client: TestClient, song: str) -> None:
    path = f"/api/v1/songs/{song}/lyric-lines"
    assert client.put(path, json={"lines": FIXED}).status_code == 401
    assert client.put(path, json={"lines": FIXED}, headers={"X-API-Key": API_KEY}).status_code == 401, "not the key"
    assert client.get(path).json()["edited"] is None


@pytest.mark.parametrize(
    "lines",
    [
        [{"text": "", "start": 1, "duration": 1}],
        [{"text": "   ", "start": 1, "duration": 1}],
        [{"text": "x" * 301, "start": 1, "duration": 1}],
        [{"text": "ok", "start": -1, "duration": 1}],
        [{"text": "ok", "start": 1, "duration": 0}],
        [{"text": "ok", "start": 1, "duration": 61}],
        [{"text": "ok", "start": 1, "duration": 1}] * 2001,
    ],
)
def test_impossible_lines_are_422(client: TestClient, song: str, lines: list[dict[str, object]]) -> None:
    assert client.put(f"/api/v1/songs/{song}/lyric-lines", json={"lines": lines}, headers=HOST_SESSION).status_code == 422


def test_lines_are_kept_in_time_order_and_trimmed(client: TestClient, song: str) -> None:
    jumbled = [{"text": " Later ", "start": 3.0, "duration": 1.0}, {"text": "Sooner", "start": 1.0, "duration": 1.0}]
    client.put(f"/api/v1/songs/{song}/lyric-lines", json={"lines": jumbled}, headers=HOST_SESSION)
    edited = client.get(f"/api/v1/songs/{song}/lyric-lines").json()["edited"]
    assert [(line["text"], line["start"]) for line in edited] == [("Sooner", 1.0), ("Later", 3.0)]


def test_unknown_songs_are_404(client: TestClient, song_id: str) -> None:
    path = f"/api/v1/songs/{song_id}/lyric-lines"
    assert client.get(path).status_code == 404
    assert client.put(path, json={"lines": FIXED}, headers=HOST_SESSION).status_code == 404


@pytest.mark.asyncio
async def test_the_player_sings_the_saved_lines_over_any_word_timing(client: TestClient, store: SongStore, song: str) -> None:
    """Word timing (an alignment or LRCLIB's words) was made for the old text, so the corrected lines replace it."""
    await store.put_word_lyrics(
        song,
        WordTimedLyrics(
            lines=[AlignedLine(text="La la lah", start=1.0, duration=2.0, words=[LyricItem(text="La", start=1.0)])]
        ),
    )
    before = client.get(f"/songs/{song}").json()
    assert (before["lyric_words"] is not None, before["lyrics_edited"]) == (True, False)

    client.put(f"/api/v1/songs/{song}/lyric-lines", json={"lines": FIXED}, headers=HOST_SESSION)
    played = client.get(f"/songs/{song}").json()
    assert (played["lyrics"], played["lyric_words"], played["lyrics_edited"]) == (FIXED, None, True)
    assert (played["lyrics_aligned"], played["plain_lyrics"]) == (False, [])


def test_a_host_reverts_to_the_songs_own_lines(client: TestClient, song: str) -> None:
    path = f"/api/v1/songs/{song}/lyric-lines"
    client.put(path, json={"lines": FIXED}, headers=HOST_SESSION)
    assert client.delete(path).status_code == 401
    assert client.delete(path, headers={"X-API-Key": API_KEY}).status_code == 401, "not the key"
    assert client.delete(path, headers=HOST_SESSION).status_code == 204
    played = client.get(f"/songs/{song}").json()
    assert (played["lyrics"], played["lyrics_edited"]) == (ORIGINAL, False)
    assert client.delete(path, headers=HOST_SESSION).status_code == 204, "reverting twice is fine"


def test_removing_a_song_removes_its_corrected_lines(client: TestClient, storage: FakeStorage, song: str) -> None:
    client.put(f"/api/v1/songs/{song}/lyric-lines", json={"lines": FIXED}, headers=HOST_SESSION)
    assert client.delete(f"/api/v1/songs/{song}", headers=HOST_SESSION).status_code in {200, 204}
    assert (LYRICS_BUCKET, f"{song}.edited.json") not in storage.objects
