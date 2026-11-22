"""The raw data routes and the lyrics shape the player depends on."""

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish

from store import SongStore


@pytest.mark.asyncio
async def test_data_routes(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    assert client.get(f"/data/melody/{song_id}").status_code == 404
    await finish(storage, song_id, melody_notes)
    assert client.get(f"/data/melody/{song_id}").json() == melody_notes
    audio = client.get(f"/data/accompaniment/{song_id}")
    assert (audio.status_code, audio.content, audio.headers["content-type"]) == (200, b"0123456789", "audio/mpeg")
    assert client.get(f"/data/vocals/{song_id}").content == b"voice"


@pytest.mark.asyncio
async def test_audio_supports_ranges(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    await finish(storage, song_id, melody_notes)
    url = f"/data/accompaniment/{song_id}"
    part = client.get(url, headers={"Range": "bytes=2-4"})
    assert (part.status_code, part.content, part.headers["content-range"]) == (206, b"234", "bytes 2-4/10")
    assert client.get(url, headers={"Range": "bytes=7-"}).content == b"789"
    assert client.get(url, headers={"Range": "bytes=-3"}).content == b"789"
    assert client.get(url, headers={"Range": "bytes=20-30"}).status_code == 416
    assert client.get(url, headers={"Range": "garbage"}).content == b"0123456789"
