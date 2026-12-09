"""Reprocessing, finding outdated songs, requeueing after a restart, and deleting songs."""

import uuid

import pytest
from conftest import AUTH
from fakes import FakeCatalog, FakePublisher, FakeStorage
from fastapi.testclient import TestClient
from helpers import use_catalog

import processing
from catalog import SongDoc, SongStatus
from settings import get_settings
from shared.config import MELODY_BUCKET, MELODY_VERSION, SEPARATION_VERSION, VOCALS_BUCKET
from shared.schemas.song_package import SongManifest
from store import SongStore

HEADERS = AUTH  # the key for the scripts' routes, a host for the rest


async def stored_song(
    store: SongStore,
    catalog: FakeCatalog | None = None,
    *,
    stems: bool = False,
    status: SongStatus = "completed",
    processing: dict[str, str] | None = None,
) -> str:
    song_id = str(uuid.uuid4())
    await store.put_song(
        song_id, SongManifest(title="Paper Lanterns", quality="fast"), b"audio", ".mp3", stems=(b"v", b"a") if stems else None
    )
    settings = get_settings()
    await store.storage.put_bytes(settings.melody_bucket, f"{song_id}.json", b"[]")
    if not stems:  # pretend separation already ran
        await store.storage.put_bytes(settings.vocals_bucket, store.vocals_key(song_id, "fast"), b"v")
        await store.storage.put_bytes(settings.accompaniment_bucket, store.accompaniment_key(song_id, "fast"), b"a")
    if catalog is not None:
        await catalog.add(song_id, SongDoc(title="Paper Lanterns", processing=processing or {}), status=status)
    return song_id


def commands(publisher: FakePublisher) -> list[tuple[str, str]]:
    return [(c.song_id, c.command.value) for c in publisher.commands()]


def test_versions() -> None:
    assert processing.versions("fast", stems_supplied=False) == {
        "separation": f"{SEPARATION_VERSION}/fast",
        "melody": MELODY_VERSION,
    }
    assert processing.versions("high", stems_supplied=True)["separation"] == "supplied"


@pytest.mark.asyncio
async def test_reprocess_removes_derived_files_and_queues_a_split(
    store: SongStore, storage: FakeStorage, publisher: FakePublisher
) -> None:
    catalog = FakeCatalog()
    song_id = await stored_song(store, catalog, processing={"separation": "0/fast", "melody": "0"})
    done = await processing.reprocess(song_id, store, publisher, get_settings(), catalog, quality="high")
    assert done.command.value == "split"
    assert (VOCALS_BUCKET, store.vocals_key(song_id, "fast")) in storage.objects  # another option: kept
    assert (MELODY_BUCKET, f"{song_id}.json") not in storage.objects
    assert await store.get_song(song_id) is not None  # the original stays
    assert commands(publisher) == [(song_id, "split")]
    params = publisher.commands()[-1].params
    assert params is not None
    assert params["quality"] == "high"
    row = catalog.songs[song_id]
    assert (row.status, row.doc.processing["separation"]) == ("queued", f"{SEPARATION_VERSION}/high")


@pytest.mark.asyncio
async def test_melody_only_keeps_the_stems(store: SongStore, storage: FakeStorage, publisher: FakePublisher) -> None:
    catalog = FakeCatalog()
    song_id = await stored_song(store, catalog, processing={"separation": "1/fast", "melody": "0"})
    done = await processing.reprocess(song_id, store, publisher, get_settings(), catalog, melody_only=True)
    assert done.command.value == "extract_melody"
    assert (VOCALS_BUCKET, store.vocals_key(song_id, "fast")) in storage.objects
    assert catalog.songs[song_id].doc.processing == {"separation": "1/fast", "melody": MELODY_VERSION}


@pytest.mark.asyncio
async def test_uploaded_stems_are_never_replaced(store: SongStore, storage: FakeStorage, publisher: FakePublisher) -> None:
    song_id = await stored_song(store, stems=True)
    done = await processing.reprocess(song_id, store, publisher, get_settings(), None)
    assert done.command.value == "extract_melody"
    assert (VOCALS_BUCKET, store.vocals_key(song_id, "supplied")) in storage.objects


async def add_stems(store: SongStore, song_id: str, option: str) -> None:
    s = store.settings
    await store.storage.put_bytes(s.vocals_bucket, store.vocals_key(song_id, option), f"v-{option}".encode())
    await store.storage.put_bytes(s.accompaniment_bucket, store.accompaniment_key(song_id, option), f"a-{option}".encode())


@pytest.mark.asyncio
async def test_reprocessing_with_another_option_keeps_the_stems_of_the_others_and_activates_it(
    store: SongStore, publisher: FakePublisher
) -> None:
    catalog = FakeCatalog()
    song_id = await stored_song(store, catalog)  # separated with "fast"
    await add_stems(store, song_id, "high")
    await processing.reprocess(song_id, store, publisher, get_settings(), catalog, quality="melband")
    assert await store.stem_options(song_id) == ["fast", "high"]
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.active_option == "melband"
    assert not await store.has_vocals(song_id)  # nothing plays until melband's stems exist
    params = publisher.commands()[-1].params
    assert params is not None
    assert params["quality"] == "melband"
    assert catalog.songs[song_id].doc.processing["separation"] == f"{SEPARATION_VERSION}/melband"


@pytest.mark.asyncio
async def test_reprocessing_an_option_replaces_only_its_own_stems(store: SongStore, publisher: FakePublisher) -> None:
    song_id = await stored_song(store)
    await add_stems(store, song_id, "high")
    await processing.reprocess(song_id, store, publisher, get_settings(), None, quality="high")
    assert await store.stem_options(song_id) == ["fast"]


@pytest.mark.asyncio
async def test_notes_are_made_from_the_active_options_vocals(store: SongStore, publisher: FakePublisher) -> None:
    catalog = FakeCatalog()
    song_id = await stored_song(store, catalog, processing={"separation": f"{SEPARATION_VERSION}/fast", "melody": "0"})
    await add_stems(store, song_id, "melband")
    await store.set_active_option(song_id, "melband")
    done = await processing.reprocess(song_id, store, publisher, get_settings(), catalog, melody_only=True)
    assert done.command.value == "extract_melody"
    params = publisher.commands()[-1].params
    assert params is not None
    assert params["audio_path"] == f"minio://{VOCALS_BUCKET}/{song_id}_melband_vocals.mp3"
    assert catalog.songs[song_id].doc.processing["separation"] == f"{SEPARATION_VERSION}/melband"


@pytest.mark.asyncio
async def test_a_song_with_uploaded_stems_can_be_separated_with_a_named_option(
    store: SongStore, publisher: FakePublisher
) -> None:
    song_id = await stored_song(store, stems=True)
    done = await processing.reprocess(song_id, store, publisher, get_settings(), None, quality="melband")
    assert done.command.value == "split"
    assert await store.stem_options(song_id) == ["supplied"]  # the upload is kept
    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.active_option == "melband"


@pytest.mark.asyncio
async def test_a_song_waiting_for_an_option_is_queued_again_with_that_option(
    store: SongStore, publisher: FakePublisher
) -> None:
    catalog = FakeCatalog()
    song_id = await stored_song(store, catalog, status="processing")
    await store.set_active_option(song_id, "bsr368")  # reprocessed with it; its stems are not there yet
    await processing.requeue_stuck(store, publisher, get_settings(), catalog)
    command = publisher.commands()[-1]
    assert (command.command.value, (command.params or {})["quality"]) == ("split", "bsr368")


@pytest.mark.asyncio
async def test_reprocess_unknown_song(store: SongStore, publisher: FakePublisher) -> None:
    with pytest.raises(processing.NotFoundError):
        await processing.reprocess(str(uuid.uuid4()), store, publisher, get_settings(), None)


@pytest.mark.asyncio
async def test_only_outdated_songs_are_reprocessed(store: SongStore, publisher: FakePublisher) -> None:
    catalog = FakeCatalog()
    current = await stored_song(store, catalog, processing=processing.versions("fast", stems_supplied=False))
    old_split = await stored_song(store, catalog, processing={"separation": "0/fast", "melody": MELODY_VERSION})
    old_notes = await stored_song(store, catalog, processing={"separation": f"{SEPARATION_VERSION}/fast", "melody": "0"})
    supplied = await stored_song(store, catalog, processing={"separation": "supplied", "melody": MELODY_VERSION})
    done = await processing.reprocess_outdated(store, publisher, get_settings(), catalog)
    assert {d.song_id: d.command.value for d in done} == {old_split: "split", old_notes: "extract_melody"}
    assert current not in {d.song_id for d in done}
    assert supplied not in {d.song_id for d in done}


@pytest.mark.asyncio
async def test_a_song_that_came_with_its_notes_is_not_made_again_when_the_melody_version_changes(
    store: SongStore, publisher: FakePublisher
) -> None:
    catalog = FakeCatalog()
    own_notes = await stored_song(
        store, catalog, processing={"separation": f"{SEPARATION_VERSION}/fast", "melody": "supplied"}
    )
    assert await processing.reprocess_outdated(store, publisher, get_settings(), catalog) == []
    assert own_notes not in dict(commands(publisher))


@pytest.mark.asyncio
async def test_unfinished_songs_are_queued_again(store: SongStore, publisher: FakePublisher) -> None:
    catalog = FakeCatalog()
    separated = await stored_song(store, catalog, status="processing")
    fresh = str(uuid.uuid4())
    await store.put_song(fresh, SongManifest(title="New"), b"audio", ".mp3")
    await catalog.add(fresh, SongDoc(title="New"), status="queued")
    finished = await stored_song(store, catalog, status="completed")
    queued = await processing.requeue_stuck(store, publisher, get_settings(), catalog)
    assert set(queued) == {separated, fresh}
    assert dict(commands(publisher)) == {separated: "extract_melody", fresh: "split"}
    assert finished not in queued


# --- over HTTP ------------------------------------------------------------------------------------------------


@pytest.fixture
def api(client: TestClient) -> tuple[TestClient, FakeCatalog]:
    catalog = FakeCatalog()
    use_catalog(client, catalog)
    return client, catalog


@pytest.mark.asyncio
async def test_reprocess_endpoint(api: tuple[TestClient, FakeCatalog], store: SongStore, publisher: FakePublisher) -> None:
    client, catalog = api
    song_id = await stored_song(store, catalog)
    assert client.post(f"/api/v1/songs/{song_id}/reprocess").status_code == 401
    response = client.post(f"/api/v1/songs/{song_id}/reprocess", json={"quality": "high"}, headers=HEADERS)
    assert (response.status_code, response.json()["command"]) == (202, "split")
    assert client.post(f"/api/v1/songs/{uuid.uuid4()}/reprocess", headers=HEADERS).status_code == 404
    assert client.post(f"/api/v1/songs/{song_id}/reprocess", json={"quality": "best"}, headers=HEADERS).status_code == 422
    publisher.fail = True
    assert client.post(f"/api/v1/songs/{song_id}/reprocess", headers=HEADERS).status_code == 503


@pytest.mark.asyncio
async def test_reprocess_all_outdated_endpoint(
    api: tuple[TestClient, FakeCatalog], store: SongStore, client: TestClient
) -> None:
    _, catalog = api
    old = await stored_song(store, catalog, processing={"separation": "0/fast", "melody": "0"})
    assert client.post("/api/v1/reprocess", headers=HEADERS).json() == {"queued": [old]}


def test_reprocess_all_needs_the_catalog(client: TestClient) -> None:
    assert client.post("/api/v1/reprocess", headers=HEADERS).status_code == 503


@pytest.mark.asyncio
async def test_delete_endpoint(api: tuple[TestClient, FakeCatalog], store: SongStore, storage: FakeStorage) -> None:
    client, catalog = api
    song_id = await stored_song(store, catalog)
    assert client.delete(f"/api/v1/songs/{song_id}").status_code == 401
    assert client.delete(f"/api/v1/songs/{song_id}", headers=HEADERS).status_code == 204
    assert not [key for key in storage.objects if song_id in key[1]]  # every object, melody included
    assert song_id not in catalog.songs
    assert client.delete(f"/api/v1/songs/{song_id}", headers=HEADERS).status_code == 404
    assert client.delete("/api/v1/songs/not-a-uuid", headers=HEADERS).status_code == 404
