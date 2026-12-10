"""
The game server against real MinIO, Redpanda and Postgres (shared/testing/servers.py and tests/pg.py start them once per run).

The unit tests run on in-memory fakes. The first tests here run the same checks on a fake and on the real thing, so
a fake that drifts from what the real server does fails here instead of hiding a bug. The rest cover what the fakes
cannot: the store's objects in real buckets, messages through a real broker, and the background status tracker and
startup chores that the unit tests switch off.
"""

import asyncio
import importlib
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from fakes import FakeStorage
from fastapi.testclient import TestClient
from kafka import KafkaConsumer, KafkaProducer
from minio.error import S3Error

from catalog import Catalog, Song
from publisher import RedpandaPublisher
from settings import get_settings
from shared.json_types import JSONObject
from shared.schemas.audio_command import AudioProcessingCommand, AudioProcessingCommandType
from shared.schemas.song_package import LyricItem, SongManifest
from shared.testing.servers import MinioServer
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, kafka_auth_settings, message_payload, message_with
from store import SongStore
from tracker import StatusTracker

NOTES = [{"pitch": 60, "start": 0.0, "duration": 0.5}, {"pitch": 64, "start": 0.5, "duration": 0.5}]


async def eventually(check: Callable[[], Awaitable[bool]], seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while not await check():
        if time.monotonic() > deadline:
            pytest.fail(f"not true after {seconds}s")
        await asyncio.sleep(0.2)


def consume(brokers: str, topic: str, count: int, seconds: float = 20.0) -> list[JSONObject]:
    consumer = KafkaConsumer(
        topic,
        bootstrap_servers=brokers.split(","),
        auto_offset_reset="earliest",
        group_id=f"t-{uuid.uuid4().hex[:8]}",
        **kafka_auth_settings(),
    )
    try:
        got: list[JSONObject] = []
        deadline = time.monotonic() + seconds
        while len(got) < count and time.monotonic() < deadline:
            for records in consumer.poll(timeout_ms=500).values():
                got += [json.loads(r.value) for r in records]
        return got
    finally:
        consumer.close()


# the fake storage behaves like MinIO ----------------------------------------------------------------------------


@pytest.fixture(params=["fake", pytest.param("real", marks=pytest.mark.integration)])
def any_storage(request: pytest.FixtureRequest) -> FakeStorage | MinioClient:
    return FakeStorage() if request.param == "fake" else request.getfixturevalue("minio_storage")


@pytest.mark.asyncio
async def test_storage_round_trip(any_storage: FakeStorage | MinioClient) -> None:
    bucket = get_settings().source_bucket
    await any_storage.put_bytes(bucket, "a.json", b"one", content_type="application/json")
    await any_storage.put_bytes(bucket, "a.json", b"two")  # overwrite
    assert await any_storage.get_object(bucket, "a.json") == b"two"
    assert await any_storage.object_exists(bucket, "a.json")
    assert not await any_storage.object_exists(bucket, "b.json")
    assert await any_storage.list_objects(bucket) == ["a.json"]
    await any_storage.delete_object(bucket, "a.json")
    await any_storage.delete_object(bucket, "a.json")  # deleting what is gone is fine
    assert await any_storage.list_objects(bucket) == []


@pytest.mark.asyncio
async def test_storage_missing_things(any_storage: FakeStorage | MinioClient) -> None:
    s = get_settings()
    assert not await any_storage.object_exists(s.melody_bucket, "never.json"), "a bucket nobody wrote to"
    with pytest.raises(S3Error) as missing:
        await any_storage.get_object(s.melody_bucket, "never.json")
    assert missing.value.code == "NoSuchKey"


@pytest.mark.asyncio
async def test_a_store_with_no_songs_yet_lists_none(any_storage: FakeStorage | MinioClient) -> None:
    """A fresh install: no bucket exists until the first song is stored (the startup backfill lists songs)."""
    assert await SongStore(any_storage, get_settings()).list_songs() == []


# the store, publisher and tracker on the real servers -----------------------------------------------------------


@pytest.mark.asyncio
async def test_a_song_through_the_store(minio_storage: MinioClient) -> None:
    store = SongStore(minio_storage, get_settings())
    song_id = str(uuid.uuid4())
    manifest = SongManifest(title="Paper Lanterns", artist="The Invented Band")
    lyrics = [LyricItem(text="la la", start=0.0, duration=1.0)]
    await store.put_song(song_id, manifest, b"audio", ".mp3", lyrics=lyrics, stems=(b"vox", b"band"))

    stored = await store.get_song(song_id)
    assert stored is not None
    assert stored.manifest.title == "Paper Lanterns"
    assert [s.song_id for s in await store.list_songs()] == [song_id]
    assert [item.text for item in await store.get_lyrics(song_id)] == ["la la"]
    assert (await store.get_vocals(song_id), await store.get_accompaniment(song_id)) == (b"vox", b"band")
    await store.put_edited_melody(song_id, NOTES)
    assert await store.get_melody(song_id) == NOTES
    await store.delete_edited_melody(song_id)
    assert await store.get_melody(song_id) is None

    await store.delete_song(song_id)
    assert await store.get_song(song_id) is None
    for bucket in (store.settings.source_bucket, store.settings.vocals_bucket, store.settings.lyrics_bucket):
        assert await minio_storage.list_objects(bucket) == [], f"{bucket} emptied"


@pytest.mark.asyncio
async def test_the_publisher_sends_what_the_tracker_reads(redpanda: str, new_topic: Callable[[str], str]) -> None:
    topic = new_topic("audio-commands")
    publisher = RedpandaPublisher()
    command = AudioProcessingCommand(song_id=str(uuid.uuid4()), command=AudioProcessingCommandType.SPLIT)
    try:
        await publisher.publish(topic, command, key=command.song_id)
    finally:
        await publisher.close()
    [message] = consume(redpanda, topic, 1)
    assert message_payload(message_with(message)) == json.loads(command.model_dump_json())


@pytest.mark.asyncio
async def test_the_tracker_follows_a_song_to_completed(
    minio_storage: MinioClient, catalog: Catalog, redpanda: str, new_topic: Callable[[str], str]
) -> None:
    store = SongStore(minio_storage, get_settings())
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title="Glass Orchard"), b"audio", ".mp3")
    from catalog import SongDoc

    await catalog.add(uuid.UUID(song_id), SongDoc(title="Glass Orchard"), status="processing")
    separated, melody = new_topic("separated-events"), new_topic("melody-events")
    tracker = StatusTracker(
        store,
        RedpandaClient(group_id=f"t-{uuid.uuid4().hex[:8]}"),
        group_id=f"t-{uuid.uuid4().hex[:8]}",
        catalog=catalog,
        stages={separated: "separation", melody: "melody"},
    )
    tracker.start()
    try:
        s = store.settings
        await minio_storage.put_bytes(s.vocals_bucket, store.vocals_key(song_id), b"vox")
        await minio_storage.put_bytes(s.accompaniment_bucket, store.accompaniment_key(song_id), b"band")
        await minio_storage.put_bytes(s.melody_bucket, f"{song_id}.json", json.dumps(NOTES).encode())
        producer = KafkaProducer(bootstrap_servers=redpanda.split(","), **kafka_auth_settings())
        for topic in (separated, melody):
            envelope = {"content": json.dumps({"song_id": song_id, "status": "complete"})}
            producer.send(topic, json.dumps(envelope).encode())
        producer.flush()
        producer.close()

        async def done() -> bool:
            row = await catalog.get(uuid.UUID(song_id))
            return row is not None and row.status == "completed" and row.doc.difficulty is not None

        await eventually(done)
    finally:
        await tracker.stop()


def test_startup_catches_up_on_real_servers(
    minio_storage: MinioClient,
    database_url: str,
    new_topic: Callable[[str], str],
    redpanda: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Startup adds stored songs the catalog lacks, and queues unfinished ones again (what the unit tests switch off)."""
    commands = new_topic("audio-commands")
    for chore in ("KARAOKE_DISABLE_BACKFILL", "KARAOKE_DISABLE_REQUEUE", "KARAOKE_DISABLE_TRACKER"):
        monkeypatch.delenv(chore, raising=False)
    monkeypatch.setenv("AUDIO_COMMAND_TOPIC", commands)
    monkeypatch.setenv("DATABASE_URL", database_url)
    store = SongStore(minio_storage, get_settings())
    song_id = str(uuid.uuid4())
    asyncio.run(store.put_song(song_id, SongManifest(title="Tin Weather"), b"audio", ".mp3"))
    asyncio.run(_truncate(database_url))

    app = importlib.import_module("main").app
    with TestClient(app):
        row = asyncio.run(_get(database_url, song_id))
        assert row is not None, "backfilled"
        assert row.doc.title == "Tin Weather"
    sent = consume(redpanda, commands, 1)
    assert [(message_payload(message_with(m)) or {}).get("song_id") for m in sent] == [song_id], "queued again"


async def _truncate(url: str) -> None:
    from sqlalchemy import text

    from db import make_engine

    engine = make_engine(url)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE songs CASCADE"))
    await engine.dispose()


async def _get(url: str, song_id: str) -> Song | None:
    from db import make_engine, make_sessions

    engine = make_engine(url)
    try:
        return await Catalog(make_sessions(engine)).get(uuid.UUID(song_id))
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_recordings_in_a_real_bucket(minio_storage: MinioClient) -> None:
    from recordings import RecordingStore

    class OneChunk:
        content_type = "audio/webm"

        async def chunks(self) -> AsyncIterator[bytes]:
            yield b"first "
            yield b"second"

    store = RecordingStore(minio_storage, get_settings().recordings_bucket, max_bytes=1000)
    assert await store.list_for("ann") == [], "no bucket yet is no takes"
    info = await store.save("ann", str(uuid.uuid4()), "audio", OneChunk())
    await store.save("bob", str(uuid.uuid4()), "video", OneChunk())
    assert await store.get_media("ann", info.recording_id) == b"first second"
    assert [i.recording_id for i in await store.list_for("ann")] == [info.recording_id]
    assert await store.delete("ann", info.recording_id)
    assert await store.list_for("ann") == []
    assert len(await store.list_for("bob")) == 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_share_links_in_a_real_bucket_beside_the_recordings(minio_storage: MinioClient) -> None:
    import hashlib

    from recordings import RecordingStore
    from shares import ShareStore
    from store import list_names

    bucket = get_settings().recordings_bucket
    shares = ShareStore(minio_storage, bucket)
    assert await shares.list_for("ann") == [], "no bucket yet is no shares"
    share, token = await shares.create("ann", "a" * 32, expires_in=60)
    names = [n for n in await list_names(minio_storage, bucket) if n]
    assert names == [f"share.{hashlib.sha256(token.encode()).hexdigest()}.json"]
    assert token.encode() not in await minio_storage.get_object(bucket, names[0])
    assert await shares.find(token) == share
    assert await RecordingStore(minio_storage, bucket, 1000).list_for("ann") == [], "a share is not a recording"
    assert await shares.revoke("ann", share.share_id)
    assert await shares.find(token) is None
    _, kept = await shares.create("bob", "a" * 32)
    _, gone = await shares.create("ann", "a" * 32)
    assert await shares.revoke_all("ann") == 1
    assert await shares.find(gone) is None
    assert await shares.find(kept) is not None


@pytest.mark.integration
@pytest.mark.asyncio
async def test_pitch_traces_in_a_real_private_bucket(minio_storage: MinioClient, minio: MinioServer) -> None:
    from pitch_traces import FIELDS, PitchTrace, PitchTraceStore

    bucket = get_settings().pitch_traces_bucket
    store = PitchTraceStore(minio_storage, bucket)
    assert await store.list() == [], "no bucket yet is no traces"
    row = [0.0, "phone", "mpm", 220.0, 0.9, 0.05, True, 220.0, 57.0, 57, 0.0]
    body = json.dumps({"version": 1, "started_at": "2026-11-25T10:00:00Z", "fields": FIELDS, "rows": [row, row]}).encode()
    info = await store.save(body, PitchTrace.model_validate_json(body))
    assert (info.frames, info.sources) == (2, ["phone"])
    assert await store.get(info.trace_id) == body
    assert [i.trace_id for i in await store.list()] == [info.trace_id]
    assert await store.get("0" * 32) is None
    policy_error = None
    try:
        minio.raw().get_bucket_policy(bucket)
    except S3Error as err:
        policy_error = err.code
    assert policy_error == "NoSuchBucketPolicy", "no public access policy: only the API reads the bucket"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_pitch_trace_caps_and_delete_on_a_real_bucket(minio_storage: MinioClient) -> None:
    from pitch_traces import FIELDS, PitchTrace, PitchTraceStore

    row = [0.0, "phone", "mpm", 220.0, 0.9, 0.05, True, 220.0, 57.0, 57, 0.0]
    body = json.dumps({"version": 1, "started_at": "2026-11-25T10:00:00Z", "fields": FIELDS, "rows": [row]}).encode()
    trace = PitchTrace.model_validate_json(body)
    store = PitchTraceStore(minio_storage, get_settings().pitch_traces_bucket, max_count=2)
    saved = [await store.save(body, trace) for _ in range(3)]
    assert [i.trace_id for i in await store.list()] == [saved[2].trace_id, saved[1].trace_id]
    assert await store.get(saved[0].trace_id) is None
    assert await store.delete(saved[1].trace_id)
    assert not await store.delete(saved[1].trace_id)
    assert [i.trace_id for i in await store.list()] == [saved[2].trace_id]


@pytest.mark.asyncio
async def test_the_stems_an_option_kept_are_listed_and_removed_with_it(any_storage: FakeStorage | MinioClient) -> None:
    store = SongStore(any_storage, get_settings())
    song_id = str(uuid.uuid4())
    await store.put_song(song_id, SongManifest(title="Paper Lanterns"), b"audio", ".mp3")
    s = store.settings
    await any_storage.put_bytes(s.vocals_bucket, f"{song_id}_stems6_vocals.mp3", b"v")
    await any_storage.put_bytes(s.accompaniment_bucket, f"{song_id}_stems6_accompaniment.mp3", b"a")
    for name in ("piano", "bass"):
        await any_storage.put_bytes(s.accompaniment_bucket, f"{song_id}_stems6_{name}.mp3", name.encode())
    assert await store.kept_stems(song_id, "stems6") == ["bass", "piano"]  # the registry's order
    assert await store.kept_stems(song_id, "high") == []  # an option that keeps none
    assert await store.get_kept_stem(song_id, "stems6", "piano") == b"piano"
    with pytest.raises(KeyError):
        await store.get_kept_stem(song_id, "stems6", "guitar")  # not one the option keeps
    with pytest.raises(KeyError):
        await store.get_kept_stem(song_id, "high", "drums")

    await store.delete_derived(song_id, option="stems6")
    assert await store.kept_stems(song_id, "stems6") == []
    assert await any_storage.list_objects(s.accompaniment_bucket) == []

    await any_storage.put_bytes(s.accompaniment_bucket, f"{song_id}_stems6_drums.mp3", b"d")
    await store.delete_song(song_id)
    assert await any_storage.list_objects(s.accompaniment_bucket) == []
