"""SongStore against the in-memory storage."""

import json

import pytest
from fakes import FakeStorage

from shared.config import ACCOMPANIMENT_BUCKET, LYRICS_BUCKET, MELODY_BUCKET, SOURCE_BUCKET, VOCALS_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from store import SongStore


@pytest.mark.asyncio
async def test_put_song_writes_audio_then_manifest(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    stored = await store.put_song(song_id, SongManifest(title="Test Tune"), b"audio", ".flac")
    assert stored.audio_key == f"{song_id}.flac"
    assert storage.objects[(SOURCE_BUCKET, f"{song_id}.flac")] == b"audio"
    assert (await store.get_song(song_id)) == stored
    assert not stored.has_lyrics
    assert not stored.has_stems


@pytest.mark.asyncio
async def test_unknown_song_is_none(store: SongStore, song_id: str) -> None:
    assert await store.get_song(song_id) is None
    assert await store.get_lyrics(song_id) == []
    assert await store.get_melody(song_id) is None


@pytest.mark.asyncio
async def test_lyrics_and_stems_are_stored_in_their_buckets(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    lyrics = [LyricItem(text="la", start=0, duration=1)]
    stored = await store.put_song(song_id, SongManifest(title="t"), b"a", ".wav", lyrics=lyrics, stems=(b"v", b"b"))
    assert stored.has_lyrics
    assert stored.has_stems
    assert json.loads(storage.objects[(LYRICS_BUCKET, f"{song_id}.json")]) == [{"text": "la", "start": 0.0, "duration": 1.0}]
    assert storage.objects[(VOCALS_BUCKET, f"{song_id}_vocals.mp3")] == b"v"
    assert storage.objects[(ACCOMPANIMENT_BUCKET, f"{song_id}_accompaniment.mp3")] == b"b"
    assert await store.has_vocals(song_id)
    assert await store.has_accompaniment(song_id)


@pytest.mark.asyncio
async def test_listing_is_newest_first_and_ignores_other_objects(store: SongStore, storage: FakeStorage) -> None:
    first, second = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    await store.put_song(first, SongManifest(title="first"), b"a", ".mp3")
    await store.put_song(second, SongManifest(title="second"), b"a", ".mp3")
    await storage.put_bytes(SOURCE_BUCKET, "stray-file.txt", b"x")
    assert [song.song_id for song in await store.list_songs()] == [second, first]


@pytest.mark.asyncio
async def test_delete_song_removes_everything(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await store.put_song(
        song_id, SongManifest(title="t"), b"a", ".mp3", lyrics=[LyricItem(text="la", start=0)], stems=(b"v", b"b")
    )
    await storage.put_bytes(MELODY_BUCKET, f"{song_id}.json", b"[]")  # written by the pipeline, not by delete_song
    await store.delete_song(song_id)
    assert await store.get_song(song_id) is None
    assert [key for key in storage.objects if key[0] != MELODY_BUCKET] == []
