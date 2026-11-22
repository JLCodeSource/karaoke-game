"""Regression: /songs/{id} and /data/lyrics/{id} must return lyrics as a list.

The stored document used to be ``{"lyrics": [...], "metadata": ...}`` and was returned as it was, which the player
could not read."""

import json

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish

from shared.config import LYRICS_BUCKET
from store import SongStore


@pytest.mark.asyncio
async def test_lyrics_come_back_as_a_list_even_from_the_old_stored_shape(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    """Regression: the stored document used to be {"lyrics": [...], "metadata": ...} and was returned as-is."""
    await add_song(store, song_id)
    await storage.put_bytes(
        LYRICS_BUCKET,
        f"{song_id}.json",
        json.dumps({"song_id": song_id, "lyrics": [{"text": "la", "start": 0, "duration": 1}], "metadata": {}}).encode(),
    )
    await finish(storage, song_id, melody_notes)
    assert client.get(f"/songs/{song_id}").json()["lyrics"] == [{"text": "la", "start": 0.0, "duration": 1.0}]
    assert client.get(f"/data/lyrics/{song_id}").json() == [{"text": "la", "start": 0.0, "duration": 1.0}]


@pytest.mark.asyncio
async def test_song_without_lyrics_has_an_empty_list(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes, vocals=False)
    body = client.get(f"/songs/{song_id}").json()
    assert body["lyrics"] == []
    assert body["vocal_audio_url"] is None
