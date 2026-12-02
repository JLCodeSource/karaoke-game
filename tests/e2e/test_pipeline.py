"""
End-to-end test of the separation and melody services through Redpanda and MinIO, without the API.

Needs the compose stack from docker-compose.e2e.yml (see README.md). Select with ``pytest -m e2e``.
"""

import contextlib
import json
import os
import time
import urllib.request
import uuid
from pathlib import Path

import pytest
from kafka import KafkaAdminClient, KafkaConsumer, KafkaProducer, TopicPartition
from kafka.admin import NewTopic
from kafka.errors import TopicAlreadyExistsError
from minio import Minio

from shared.utils.synth_clip import write_wav  # tests/e2e/conftest.py puts the repository root on sys.path

pytestmark = pytest.mark.e2e


BROKER = os.getenv("E2E_BROKER", "localhost:19092")
# The stack's broker is TLS and requires a login (scripts/test-changed.sh exports both, as it does for the compose stack)
LOGIN = {
    "security_protocol": "SASL_SSL",
    "ssl_cafile": os.environ["REDPANDA_TLS_CA"],
    "sasl_mechanism": "SCRAM-SHA-256",
    "sasl_plain_username": os.environ["REDPANDA_SASL_USER"],
    "sasl_plain_password": os.environ["REDPANDA_SASL_PASSWORD"],
}
MINIO_ENDPOINT = os.getenv("E2E_MINIO_ENDPOINT", "localhost:9000")
MINIO_KEY = os.getenv("MINIO_ACCESS_KEY", "")
MINIO_SECRET = os.getenv("MINIO_SECRET_KEY", "")
TIMEOUT = float(os.getenv("E2E_TIMEOUT", "900"))

# Names the services use by default (see separation_service.py, notes_service.py)
COMMAND_TOPIC = "audio-commands"
SEPARATED_TOPIC = "separated-events"
MELODY_TOPIC = "melody-events"
SOURCE_BUCKET = "karaoke-source"
VOCAL_BUCKET = "karaoke-vocals"
ACCOMPANIMENT_BUCKET = "karaoke-accompaniment"
MELODY_BUCKET = "karaoke-melody"


@pytest.fixture(scope="module")
def minio_client() -> Minio:
    client = Minio(MINIO_ENDPOINT, access_key=MINIO_KEY, secret_key=MINIO_SECRET, secure=False)
    deadline = time.time() + 120
    while True:
        try:
            client.list_buckets()
            break
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(2)
    if not client.bucket_exists(SOURCE_BUCKET):
        client.make_bucket(SOURCE_BUCKET)
    return client


@pytest.fixture(scope="module")
def topics() -> None:
    """Create the topics up front so the consumers below can be assigned before any event exists."""
    deadline = time.time() + 120
    while True:
        try:
            admin = KafkaAdminClient(bootstrap_servers=[BROKER], **LOGIN)
            break
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(2)
    for name in (COMMAND_TOPIC, SEPARATED_TOPIC, MELODY_TOPIC):
        with contextlib.suppress(TopicAlreadyExistsError):
            admin.create_topics([NewTopic(name=name, num_partitions=1, replication_factor=1)])
    admin.close()


def _unwrap(value: dict[str, object]) -> dict[str, object]:
    """Events and commands travel as {"content": "<json>", ...} (shared/utils/redpanda.py)."""
    content = value["content"]
    decoded: object = json.loads(content) if isinstance(content, str) else content
    assert isinstance(decoded, dict), f"not a JSON object: {decoded!r}"
    return decoded


def _collect(consumer: KafkaConsumer, song_id: str, sinks: dict[str, list[dict[str, object]]]) -> None:
    for records in consumer.poll(timeout_ms=1000).values():
        for record in records:
            event = _unwrap(record.value)
            if event.get("song_id") == song_id:
                sinks[record.topic].append(event)


def _statuses(events: list[dict[str, object]]) -> list[str]:
    return [str(event["status"]) for event in events]


SERVICE_PORTS = {
    "separation-service": int(os.getenv("E2E_SEPARATION_PORT", "5002")),
    "notes-service": int(os.getenv("E2E_NOTES_PORT", "5003")),
    "karaoke-app": int(os.getenv("E2E_API_URL", "http://localhost:8000").rsplit(":", 1)[1]),
}


@pytest.mark.parametrize(("name", "port"), list(SERVICE_PORTS.items()))
def test_service_images_run_and_report_healthy(name: str, port: int) -> None:
    """Smoke test of the final (runtime-stage) images: they start under compose and answer /health."""
    deadline = time.time() + 120
    while True:
        try:
            with urllib.request.urlopen(f"http://localhost:{port}/health", timeout=5) as response:
                body = json.loads(response.read())
            break
        except Exception:
            if time.time() > deadline:
                raise
            time.sleep(2)
    assert body["status"] == "ok"
    assert body["service"] == name


@pytest.mark.usefixtures("topics")  # the event and command topics must exist first
def test_clip_is_separated_and_melody_extracted(minio_client: Minio, tmp_path: Path) -> None:
    clip = write_wav(tmp_path / "clip.wav")
    song_id = f"e2e-{uuid.uuid4().hex[:8]}"
    request_id = f"req-{uuid.uuid4().hex[:8]}"

    # Subscribe to the event topics before anything is sent, from the end, so only this run's events show up.
    consumer = KafkaConsumer(
        bootstrap_servers=[BROKER],
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
        auto_offset_reset="latest",
        enable_auto_commit=False,
        **LOGIN,
    )
    partitions = [TopicPartition(SEPARATED_TOPIC, 0), TopicPartition(MELODY_TOPIC, 0)]
    consumer.assign(partitions)
    consumer.seek_to_end(*partitions)
    for partition in partitions:
        consumer.position(partition)  # resolves the end offset now, not lazily after the command is sent

    # What the ingest endpoint would have stored: the song's audio in MinIO at <source_bucket>/<song_id>.wav
    minio_client.fput_object(SOURCE_BUCKET, f"{song_id}.wav", str(clip), content_type="audio/wav")

    command = {
        "song_id": song_id,
        "user_id": "e2e-user",
        "command": "split",
        # "fast" is the small MDX-Net model: the default "high" one is 610 MB and slow on CPU
        "params": {"quality": "fast", "source_key": f"{song_id}.wav"},
        "request_id": request_id,
        "version": "1.0",
    }
    producer = KafkaProducer(bootstrap_servers=[BROKER], value_serializer=lambda v: json.dumps(v).encode("utf-8"), **LOGIN)
    producer.send(
        COMMAND_TOPIC,
        key=song_id.encode(),
        value={"content": json.dumps(command), "timestamp": int(time.time() * 1000), "client_id": "e2e-test"},
    ).get(timeout=30)
    producer.close()

    separated: list[dict[str, object]] = []
    melody: list[dict[str, object]] = []
    sinks = {SEPARATED_TOPIC: separated, MELODY_TOPIC: melody}
    deadline = time.time() + TIMEOUT
    try:
        while time.time() < deadline:
            _collect(consumer, song_id, sinks)
            for event in separated + melody:
                assert event["status"] != "error", f"service reported an error: {event}"
            if "complete" in _statuses(melody):
                break
        else:
            pytest.fail(f"pipeline did not finish in {TIMEOUT:.0f}s; separated={separated} melody={melody}")
    finally:
        consumer.close()

    assert _statuses(separated)[:3] == ["pending", "processing", "complete"], separated
    assert _statuses(melody)[:3] == ["pending", "processing", "complete"], melody
    assert all(event["request_id"] == request_id for event in separated + melody)
    melody_complete = next(event for event in melody if event["status"] == "complete")
    assert melody_complete["midi_minio_key"] == f"minio://{MELODY_BUCKET}/{song_id}.mid"
    assert melody_complete["json_minio_key"] == f"minio://{MELODY_BUCKET}/{song_id}.json"

    # Objects: both stems are non-empty audio, the MIDI file is a MIDI file, the JSON is a note list.
    for bucket, key in (
        (VOCAL_BUCKET, f"{song_id}_fast_vocals.mp3"),
        (ACCOMPANIMENT_BUCKET, f"{song_id}_fast_accompaniment.mp3"),
    ):
        size = minio_client.stat_object(bucket, key).size
        assert size is not None, f"{bucket}/{key} has no size"
        assert size > 1000, f"{bucket}/{key} is empty or tiny"

    response = minio_client.get_object(MELODY_BUCKET, f"{song_id}.mid")
    try:
        assert response.read(4) == b"MThd"
    finally:
        response.close()
        response.release_conn()

    response = minio_client.get_object(MELODY_BUCKET, f"{song_id}.json")
    try:
        notes = json.loads(response.read())
    finally:
        response.close()
        response.release_conn()
    assert isinstance(notes, list)
    assert all({"pitch", "start", "duration"} <= note.keys() for note in notes)
