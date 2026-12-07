"""SongStore against the in-memory storage."""

import json
import logging

import pytest
from fakes import FakeStorage
from minio.error import MinioException

from shared.config import ACCOMPANIMENT_BUCKET, LYRICS_BUCKET, MELODY_BUCKET, SOURCE_BUCKET, VOCALS_BUCKET
from shared.schemas.song_package import LyricItem, SongManifest
from shared.testing.logs import logged, text_of  # noqa: F401 - logged is a fixture, found by name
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
    assert storage.objects[(VOCALS_BUCKET, f"{song_id}_supplied_vocals.mp3")] == b"v"
    assert storage.objects[(ACCOMPANIMENT_BUCKET, f"{song_id}_supplied_accompaniment.mp3")] == b"b"
    assert stored.active_option == "supplied"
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


async def put_stems(storage: FakeStorage, song_id: str, option: str | None, tag: bytes) -> None:
    infix = f"_{option}" if option else ""
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}{infix}_vocals.mp3", b"v-" + tag)
    await storage.put_bytes(ACCOMPANIMENT_BUCKET, f"{song_id}{infix}_accompaniment.mp3", b"a-" + tag)


@pytest.mark.asyncio
async def test_a_song_keeps_the_stems_of_every_option_and_reads_the_active_one(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    await put_stems(storage, song_id, "high", b"high")
    await put_stems(storage, song_id, "melband", b"melband")
    await store.set_active_option(song_id, "melband")
    assert (await store.get_song(song_id)).active_option == "melband"  # type: ignore[union-attr]
    assert await store.get_vocals(song_id) == b"v-melband"
    assert await store.get_accompaniment(song_id) == b"a-melband"
    assert await store.get_vocals(song_id, option="high") == b"v-high"
    assert await store.get_accompaniment(song_id, option="high") == b"a-high"
    assert await store.has_vocals(song_id, option="fast") is False


@pytest.mark.asyncio
async def test_the_options_a_song_has_are_the_ones_with_both_stems(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    assert await store.stem_options(song_id) == []
    await put_stems(storage, song_id, "melband", b"m")
    await put_stems(storage, song_id, "fast", b"f")
    await storage.put_bytes(VOCALS_BUCKET, f"{song_id}_high_vocals.mp3", b"half")  # a separation that did not finish
    assert await store.stem_options(song_id) == ["fast", "melband"]  # in the registry's order


@pytest.mark.asyncio
async def test_stems_from_before_options_are_read_through_the_plain_keys(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    await put_stems(storage, song_id, None, b"old")
    old = (await store.get_song(song_id)).model_copy(update={"active_option": None})  # type: ignore[union-attr]
    await storage.put_bytes(SOURCE_BUCKET, store.manifest_key(song_id), old.model_dump_json().encode())
    assert await store.get_vocals(song_id) == b"v-old"
    assert await store.has_accompaniment(song_id)


@pytest.mark.asyncio
async def test_choosing_an_active_option_for_an_unknown_song_fails(store: SongStore, song_id: str) -> None:
    with pytest.raises(KeyError):
        await store.set_active_option(song_id, "high")


@pytest.mark.asyncio
async def test_deleting_derived_files_keeps_the_stems_of_the_other_options(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    for option in ("high", "melband", None):
        await put_stems(storage, song_id, option, b"x")
    await store.delete_derived(song_id, option="melband")
    assert await store.stem_options(song_id) == ["high"]
    assert not await store.has_vocals(song_id, option="melband")
    assert (VOCALS_BUCKET, f"{song_id}_vocals.mp3") not in storage.objects  # the plain keys are replaced by the new run


@pytest.mark.asyncio
async def test_deleting_derived_files_can_keep_every_stem(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    await put_stems(storage, song_id, "melband", b"x")
    await store.delete_derived(song_id, keep_stems=True, option="melband")
    assert await store.stem_options(song_id) == ["melband"]


@pytest.mark.asyncio
async def test_deleting_a_song_removes_the_stems_of_every_option(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")
    for option in ("fast", "high", "melband", "bsr368", "supplied", None):
        await put_stems(storage, song_id, option, b"x")
    await store.delete_song(song_id)
    assert storage.objects == {}


@pytest.mark.asyncio
async def test_a_song_without_uploaded_stems_is_active_on_the_option_it_will_be_separated_with(
    store: SongStore, song_id: str
) -> None:
    stored = await store.put_song(song_id, SongManifest(title="t", quality="melband"), b"a", ".mp3")
    assert stored.active_option == "melband"


@pytest.mark.asyncio
async def test_a_failed_removal_logs_the_bucket_and_error_class_not_the_key(
    store: SongStore,
    storage: FakeStorage,
    song_id: str,
    logged: list[logging.LogRecord],  # noqa: F811 - the fixture, imported by name
) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")

    async def refuse(bucket: str, key: str) -> None:
        message = f"cannot delete {bucket}/{key}"
        raise MinioException(message)

    storage.delete_object = refuse  # type: ignore[method-assign,assignment]
    await store.delete_song(song_id)
    said = text_of(logged)
    assert "could not remove" in said
    assert "MinioException" in said
    assert song_id not in said
    assert ".mp3" not in said
