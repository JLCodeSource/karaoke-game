"""Per-stage status derived from the objects in MinIO."""

import json

import pytest
from fakes import FakeStorage

from shared.config import ACCOMPANIMENT_BUCKET, MELODY_BUCKET, VOCALS_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from status import compute_status, read_recorded
from store import SongStore


async def add(
    store: SongStore, song_id: str, *, lyrics: list[LyricItem] | None = None, stems: tuple[bytes, bytes] | None = None
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3", lyrics=lyrics, stems=stems)


@pytest.mark.asyncio
async def test_unknown_song_has_no_status(store: SongStore, song_id: str) -> None:
    assert await compute_status(store, song_id) is None


@pytest.mark.asyncio
async def test_a_fresh_song_is_queued(store: SongStore, song_id: str) -> None:
    await add(store, song_id)
    status = await compute_status(store, song_id)
    assert status is not None
    assert (status.status, status.progress) == ("queued", 5)
    assert status.stages == {"upload": "complete", "separation": "pending", "melody": "pending", "lyrics": "none"}


@pytest.mark.asyncio
async def test_objects_decide_what_is_complete(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await add(store, song_id, lyrics=[])
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", b"v")
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}_high_accompaniment.mp3", b"a")
    status = await compute_status(store, song_id)
    assert status is not None
    assert (status.status, status.progress) == ("processing", 50)
    assert status.stages["lyrics"] == "complete"

    await storage.put_bytes(MELODY_BUCKET, f"{song_id}.json", json.dumps([]).encode())
    status = await compute_status(store, song_id)
    assert status is not None
    assert (status.status, status.progress) == ("completed", 100)


@pytest.mark.asyncio
async def test_without_recorded_state_nothing_is_read(store: SongStore, song_id: str) -> None:
    assert await read_recorded(store, song_id) == {"stages": {}, "error": None}
