"""Stage state recorded from separator and melody events, and the tracker that consumes them."""

import asyncio
import json
from typing import override

import pytest
from fakes import FakeCatalog, FakeStorage

from catalog import SongDoc
from shared.config import MELODY_EVENTS_TOPIC, SEPARATED_EVENTS_TOPIC, SOURCE_BUCKET
from shared.json_types import JSONObject
from shared.schemas.separated_event import SeparatedEvent, SeparatedEventStatus
from shared.schemas.song_package import SongManifest
from shared.separation_options import stem_key
from shared.utils.redpanda import Message, message_payload, message_with
from status import compute_status
from store import SongStore
from tracker import EventSource, StatusTracker, record_event


async def add(store: SongStore, song_id: str) -> None:
    await store.put_song(song_id, SongManifest(title="t"), b"a", ".mp3")


class NoEvents(EventSource):
    """An event source that never delivers anything (for tests that hand messages to the tracker directly)."""

    @override
    async def connect(self) -> None:
        pass

    @override
    async def subscribe(self, topics: list[str], group_id: str | None = None) -> None:
        pass

    @override
    async def poll_messages(self, timeout_ms: int = 1000) -> list[Message]:
        return []


def message(topic: str, event: JSONObject) -> Message:
    return message_with({"content": json.dumps(event), "timestamp": 1, "client_id": "x"}, topic=topic)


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


def test_the_payload_is_read_from_the_message_envelope() -> None:
    assert message_payload(message("t", {"a": 1})) == {"a": 1}
    assert message_payload(message_with({"content": {"a": 1}})) == {"a": 1}
    assert message_payload(message_with("plain")) is None
    assert message_payload(message_with({"content": "{broken"})) is None


@pytest.mark.asyncio
async def test_tracker_handles_messages_as_the_services_send_them(
    store: SongStore, storage: FakeStorage, song_id: str
) -> None:
    await add(store, song_id)
    tracker = StatusTracker(store, client=NoEvents())
    event = SeparatedEvent(song_id=song_id, status=SeparatedEventStatus.COMPLETE)
    await tracker.handle(message(SEPARATED_EVENTS_TOPIC, json.loads(event.model_dump_json())))
    await tracker.handle(message_with(None, topic=SEPARATED_EVENTS_TOPIC))  # malformed: ignored, no exception
    recorded = json.loads(storage.objects[(SOURCE_BUCKET, f"{song_id}.status.json")])
    assert recorded["stages"] == {"separation": "complete"}


@pytest.mark.asyncio
async def test_events_keep_the_catalog_status_current(store: SongStore, song_id: str) -> None:
    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"}, catalog)
    assert catalog.songs[song_id].status == "processing"
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "error", "error": "x"}, catalog)
    assert catalog.songs[song_id].status == "failed"


@pytest.mark.asyncio
async def test_a_finished_melody_rates_the_song(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    from helpers import finish

    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    await finish(storage, song_id, [{"pitch": 60 + i % 5, "start": i * 0.5, "duration": 0.4} for i in range(20)])
    await record_event(store, MELODY_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"}, catalog)
    assert catalog.songs[song_id].doc.difficulty is None
    await record_event(store, MELODY_EVENTS_TOPIC, {"song_id": song_id, "status": "complete"}, catalog)
    difficulty = catalog.songs[song_id].doc.difficulty
    assert difficulty is not None
    assert (difficulty["stars"], difficulty["highest"]) == (1, "E4")


class Broken(NoEvents):
    """An event source whose broker is away."""

    @override
    async def connect(self) -> None:
        msg = "broker away"
        raise ConnectionError(msg)


@pytest.mark.asyncio
async def test_a_lost_broker_is_retried_with_a_doubling_delay_capped_at_30s(
    store: SongStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Characterisation: run() never raises on broker errors; it sleeps 1, 2, 4 ... 30 seconds between attempts."""
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) == 8:
            raise asyncio.CancelledError

    monkeypatch.setattr("tracker.asyncio.sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await StatusTracker(store, client=Broken()).run()
    assert delays == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0]


@pytest.mark.asyncio
async def test_stop_before_start_does_nothing(store: SongStore) -> None:
    await StatusTracker(store, client=NoEvents()).stop()


@pytest.mark.asyncio
async def test_an_event_for_a_song_that_vanished_leaves_the_catalog_alone(
    store: SongStore, monkeypatch: pytest.MonkeyPatch, song_id: str
) -> None:
    """Characterisation: if the song's status can no longer be computed after the event is stored, the catalog is untouched."""

    async def gone(*_: object) -> None:
        return None

    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    monkeypatch.setattr("tracker.compute_status", gone)
    assert await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "status": "processing"}, catalog)
    assert catalog.songs[song_id].status == "queued"


async def _options(store: SongStore, song_id: str) -> object:
    status = await compute_status(store, song_id)
    assert status is not None
    return status.model_dump().get("options")


@pytest.mark.asyncio
async def test_a_later_run_is_recorded_for_its_option_and_leaves_the_song_alone(store: SongStore, song_id: str) -> None:
    catalog = FakeCatalog()
    await add(store, song_id)
    await catalog.add(song_id, SongDoc(title="t"))
    later: JSONObject = {"song_id": song_id, "option": "melband", "later": True}
    await record_event(store, SEPARATED_EVENTS_TOPIC, {**later, "status": "processing"}, catalog)
    await record_event(store, SEPARATED_EVENTS_TOPIC, {**later, "status": "error", "error": "out of memory"}, catalog)

    status = await compute_status(store, song_id)
    assert status is not None
    assert (status.stages["separation"], status.status, status.error) == ("pending", "queued", None)
    assert catalog.songs[song_id].status != "failed"
    assert await _options(store, song_id) == {"melband": "error"}


@pytest.mark.asyncio
async def test_the_first_run_is_recorded_for_its_option_too(store: SongStore, song_id: str) -> None:
    await add(store, song_id)
    await record_event(store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "option": "fast", "status": "processing"})

    status = await compute_status(store, song_id)
    assert status is not None
    assert status.stages["separation"] == "processing"
    assert await _options(store, song_id) == {"fast": "processing"}


@pytest.mark.asyncio
async def test_an_option_whose_stems_are_stored_is_complete(store: SongStore, storage: FakeStorage, song_id: str) -> None:
    await add(store, song_id)
    await record_event(
        store, SEPARATED_EVENTS_TOPIC, {"song_id": song_id, "option": "high", "later": True, "status": "processing"}
    )
    for bucket, part in ((store.settings.vocals_bucket, "vocals"), (store.settings.accompaniment_bucket, "accompaniment")):
        await storage.put_bytes(bucket, stem_key(song_id, "high", part), b"mp3", content_type="audio/mpeg")

    assert await _options(store, song_id) == {"high": "complete"}
