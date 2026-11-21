"""Stage state recorded from separator and melody events, and the tracker that consumes them."""

import json

import pytest
from fakes import FakeStorage

from shared.config import MELODY_EVENTS_TOPIC, SEPARATED_EVENTS_TOPIC, SOURCE_BUCKET
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.schemas.song_package import SongManifest
from status import compute_status
from store import SongStore
from tracker import StatusTracker, record_event, unwrap


async def add(store: SongStore, song_id: str) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")


def message(topic: str, event: dict) -> dict:
    return {"topic": topic, "value": {"content": json.dumps(event), "timestamp": 1, "client_id": "x"}}


@pytest.mark.asyncio
async def test_events_update_stage_state(store: SongStore, song_id: str) -> None:
    await add(store, song_id)
    assert await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"})
    status = await compute_status(store, song_id)
    assert status is not None
    assert status.stages["separation"] == "processing"
    assert status.status == "processing"


@pytest.mark.asyncio
async def test_an_error_event_fails_the_song_with_its_message(store: SongStore, song_id: str) -> None:
    await add(store, song_id)
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "error", "error": "model failed to load"})
    status = await compute_status(store, song_id)
    assert status is not None
    assert (status.status, status.error) == ("failed", "model failed to load")


@pytest.mark.asyncio
async def test_events_for_other_songs_and_topics_are_ignored(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    assert not await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"})  # unknown song
    await add(store, song_id)
    assert not await record_event(store, "some-other-topic", {"song_id": song_id, "status": "complete"})
    assert not await record_event(store, MELODY_EVENTS_TOPIC, {"song_id": song_id, "status": "bogus"})
    assert (SOURCE_BUCKET, f"{song_id}.status.json") not in storage.objects


def test_unwrap_reads_the_message_envelope() -> None:
    assert unwrap(message("t", {"a": 1})) == {"a": 1}
    assert unwrap({"value": {"content": {"a": 1}}}) == {"a": 1}
    assert unwrap({"value": "plain"}) is None
    assert unwrap({"value": {"content": "{broken"}}) is None


@pytest.mark.asyncio
async def test_tracker_handles_messages_as_the_services_send_them(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await add(store, song_id)
    tracker = StatusTracker(store, client=None)
    event = SeparatedEvent(song_id=song_id, status=SeparatedEventStatus.COMPLETE)
    await tracker.handle(message(SEPARATED_EVENTS_TOPIC, json.loads(event.model_dump_json())))
    await tracker.handle({"topic": SEPARATED_EVENTS_TOPIC, "value": None})  # malformed: ignored, no exception
    recorded = json.loads(storage.objects[(SOURCE_BUCKET, f"{song_id}.status.json")])
    assert recorded["stages"] == {"separation": "complete"}


@pytest.mark.asyncio
async def test_events_keep_the_catalog_status_current(store: SongStore, song_id: str) -> None:
    from fakes import FakeCatalog

    from catalog import SongDoc

    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"}, catalog)  # type: ignore[arg-type]
    assert catalog.songs[song_id].status == "processing"
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "error", "error": "x"}, catalog)  # type: ignore[arg-type]
    assert catalog.songs[song_id].status == "failed"


@pytest.mark.asyncio
async def test_a_finished_melody_rates_the_song(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    from fakes import FakeCatalog
    from helpers import finish

    from catalog import SongDoc

    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    await finish(storage, song_id, [{"pitch": 60 + i % 5, "start": i * 0.5, "duration": 0.4} for i in range(20)])
    await record_event(store, MELODY_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"}, catalog)  # type: ignore[arg-type]
    assert catalog.songs[song_id].doc.difficulty is None
    await record_event(store, MELODY_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"}, catalog)  # type: ignore[arg-type]
    assert catalog.songs[song_id].doc.difficulty["stars"] == 1
    assert catalog.songs[song_id].doc.difficulty["highest"] == "E4"
