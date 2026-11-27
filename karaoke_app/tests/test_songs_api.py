"""Reading songs back: status, the player's /songs/{id}, the data routes, listing and ranges."""

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from helpers import add_song, finish

from shared.config import ACCOMPANIMENT_BUCKET, VOCALS_BUCKET
from store import SongStore


@pytest.mark.asyncio
async def test_unknown_and_malformed_ids_are_404(client: TestClient) -> None:
    for path in ("/songs/3f6c1e0e-9a41-4b1c-8a60-2f4d8f0f3a11", "/songs/not-a-uuid", "/songs/..%2Fsecret", "/songs/x/status"):
        assert client.get(path).status_code == 404, path
    assert client.get("/data/vocals/not-a-uuid").status_code == 404


@pytest.mark.asyncio
async def test_status_follows_the_pipeline(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id)
    queued = client.get(f"/songs/{song_id}/status").json()
    assert queued["status"] == "queued"
    assert queued["stages"] == {"upload": "complete", "separation": "pending", "melody": "pending", "lyrics": "none"}

    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", b"v")
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}_high_accompaniment.mp3", b"a")
    mid = client.get(f"/songs/{song_id}/status").json()
    assert mid["status"] == "processing"
    assert mid["stages"]["separation"] == "complete"
    assert mid["progress"] == 50

    await finish(storage, song_id, melody_notes)
    done = client.get(f"/songs/{song_id}/status").json()
    assert (done["status"], done["progress"]) == ("completed", 100)


@pytest.mark.asyncio
async def test_song_data_is_409_until_ready_then_complete(
    client: TestClient, store: SongStore, storage: FakeStorage, song_id: str, melody_notes: list[dict[str, float]]
) -> None:
    await add_song(store, song_id, lyrics=[])
    assert client.get(f"/songs/{song_id}").status_code == 409
    await finish(storage, song_id, melody_notes)
    body = client.get(f"/songs/{song_id}").json()
    assert body["song_id"] == song_id
    assert body["title"] == "Test Tune"
    assert body["artist"] == "Nobody"
    assert body["melody_notes"] == melody_notes
    assert body["audio_url"] == f"/data/accompaniment/{song_id}"
    assert body["vocal_audio_url"] == f"/data/vocals/{song_id}"


@pytest.mark.asyncio
async def test_listing_newest_first_with_status(
    client: TestClient, store: SongStore, storage: FakeStorage, melody_notes: list[dict[str, float]]
) -> None:
    first, second = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    await add_song(store, first)
    await add_song(store, second)
    await finish(storage, first, melody_notes)
    rows = client.get("/api/v1/songs").json()
    assert [r["song_id"] for r in rows] == [second, first]
    assert [r["status"] for r in rows] == ["queued", "completed"]
    assert rows[0]["title"] == "Test Tune"


def test_health_endpoints_still_work(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok", "service": "karaoke-app"}
