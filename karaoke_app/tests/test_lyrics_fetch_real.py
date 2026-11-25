"""The lyrics fetch on a real MinIO and Postgres (the fakes are checked against them here)."""

import httpx
import pytest
from test_lrclib_words import record

from catalog import Catalog, SongDoc
from lyrics_fetch import backfill_lyrics, fetch_lyrics
from settings import get_settings
from shared.schemas.song_package import SongManifest
from shared.utils.minio import MinioClient
from store import SongStore


@pytest.mark.integration
@pytest.mark.asyncio
async def test_fetching_on_real_storage_and_catalog(minio_storage: MinioClient, catalog: Catalog) -> None:
    store = SongStore(minio_storage, get_settings())
    ids: dict[str, str] = {}
    for title in ("Test Tune", "Quiet Tune"):
        manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
        made = await store.put_song(f"00000000-0000-4000-8000-00000000000{len(ids) + 1}", manifest, b"audio", ".wav")
        await catalog.add(made.song_id, SongDoc(title=title, artist="Nobody", duration=20.0))
        ids[title] = made.song_id
    # LRCLIB knows one of them (the fake answers by the title asked for)
    answers = {"Test Tune": [record()], "Quiet Tune": []}

    def by_title(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers[request.url.params["track_name"]])

    client = httpx.AsyncClient(transport=httpx.MockTransport(by_title))

    statuses = [(await fetch_lyrics(store, catalog, client, song_id)).status for song_id in ids.values()]
    assert statuses == ["found", "not_found"]
    assert [i.text for i in await store.get_lyrics(ids["Test Tune"])] == ["la la la", "hey ho"]
    stored = await store.get_song(ids["Test Tune"])
    assert stored is not None
    assert stored.has_lyrics
    found = await catalog.get(ids["Test Tune"])
    missed = await catalog.get(ids["Quiet Tune"])
    assert found is not None
    assert missed is not None
    assert found.doc.has_lyrics
    assert (missed.doc.model_extra or {})["lyrics_lookup"]["status"] == "not_found"  # survives the JSONB round trip

    again = [(await fetch_lyrics(store, catalog, client, song_id)).status for song_id in ids.values()]
    assert again == ["already_has", "not_found"]  # a song with lyrics is left alone; a miss is asked about again


@pytest.mark.integration
@pytest.mark.asyncio
async def test_plain_lyrics_on_real_storage(minio_storage: MinioClient) -> None:
    store = SongStore(minio_storage, get_settings())
    song_id = "00000000-0000-4000-8000-0000000000a1"
    await store.put_song(song_id, SongManifest(title="Test Tune"), b"audio", ".wav")
    assert await store.get_plain_lyrics(song_id) == []
    await store.put_plain_lyrics(song_id, ["la la la", "hey ho"])
    assert await store.get_plain_lyrics(song_id) == ["la la la", "hey ho"]
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.has_lyrics
    await store.delete_song(song_id)
    assert await minio_storage.list_objects(store.settings.lyrics_bucket) == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_the_backfill_on_real_storage_and_catalog(minio_storage: MinioClient, catalog: Catalog) -> None:
    store = SongStore(minio_storage, get_settings())
    ids: dict[str, str] = {}
    for title in ("Test Tune", "Quiet Tune"):
        manifest = SongManifest(title=title, artist="Nobody", duration=20.0)
        made = await store.put_song(f"00000000-0000-4000-8000-00000000000{len(ids) + 1}", manifest, b"audio", ".wav")
        await catalog.add(made.song_id, SongDoc(title=title, artist="Nobody", duration=20.0))
        ids[title] = made.song_id
    # LRCLIB knows one of them (the fake answers by the title asked for)
    answers = {"Test Tune": [record()], "Quiet Tune": []}

    def by_title(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers[request.url.params["track_name"]])

    client = httpx.AsyncClient(transport=httpx.MockTransport(by_title))

    first = await backfill_lyrics(store, catalog, client, interval=0)
    assert (first.found, first.not_found) == (1, 1)
    assert [i.text for i in await store.get_lyrics(ids["Test Tune"])] == ["la la la", "hey ho"]
    stored = await store.get_song(ids["Test Tune"])
    assert stored is not None
    assert stored.has_lyrics
    found = await catalog.get(ids["Test Tune"])
    missed = await catalog.get(ids["Quiet Tune"])
    assert found is not None
    assert missed is not None
    assert found.doc.has_lyrics
    assert (missed.doc.model_extra or {})["lyrics_lookup"]["status"] == "not_found"  # survives the JSONB round trip

    second = await backfill_lyrics(store, catalog, client, interval=0)
    assert (second.found, second.skipped) == (0, 2)
    third = await backfill_lyrics(store, catalog, client, interval=0, retry_missing=True)
    assert (third.not_found, third.skipped) == (1, 1)
