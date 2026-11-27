"""
Pytest configuration and shared fixtures for Notes service tests.

This file contains all shared fixtures and configuration used across
Notes service test files, following pytest best practices.
"""

import asyncio
import contextlib
import tempfile
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from pathlib import Path
from typing import Protocol

import pytest
import pytest_asyncio
import urllib3
from fastapi import FastAPI
from minio.error import MinioException

from main import NotesEndpoints, app, lifespan
from melody_extractor import MelodyExtractor
from notes_command_consumer import NotesCommandConsumer
from notes_command_handler import NotesCommandHandler
from notes_event_producer import NotesEventProducer
from shared.schemas.audio_command import AudioProcessingCommand
from shared.schemas.melody_event import MelodyEvent
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, RedpandaClientError, create_redpanda_client, message_payload

# Real MinIO and Redpanda for the whole run (shared/testing/servers.py): started once, or the TEST_* servers when set.
pytest_plugins = ("shared.testing.servers",)


@pytest.fixture(scope="session", autouse=True)
def _real_servers(service_env: None) -> None:
    """Every test here runs with MINIO_* and REDPANDA_BROKERS pointing at the test servers."""


@pytest_asyncio.fixture
async def melody_bucket(minio_client: MinioClient) -> AsyncGenerator[str, None]:
    """Create unique melody bucket for testing with automatic cleanup."""
    bucket_name = f"test-melody-bucket-{uuid.uuid4().hex[:8]}"

    try:
        # Create the bucket
        await minio_client.create_bucket(bucket_name)
        yield bucket_name
    finally:
        # Cleanup: delete the bucket
        try:
            await minio_client.delete_bucket(bucket_name)
        except (MinioException, urllib3.exceptions.HTTPError) as e:
            logger.warning("Failed to cleanup melody bucket %s: %s", bucket_name, e)


@pytest_asyncio.fixture
async def vocal_bucket(minio_client: MinioClient) -> AsyncGenerator[str, None]:
    """Create unique vocal bucket for testing with automatic cleanup."""
    bucket_name = f"test-vocal-bucket-{uuid.uuid4().hex[:8]}"

    try:
        # Create the bucket
        await minio_client.create_bucket(bucket_name)
        yield bucket_name
    finally:
        # Cleanup: delete the bucket
        try:
            await minio_client.delete_bucket(bucket_name)
        except (MinioException, urllib3.exceptions.HTTPError) as e:
            logger.warning("Failed to cleanup vocal bucket %s: %s", bucket_name, e)


@pytest_asyncio.fixture
async def event_topic(redpanda_client: RedpandaClient) -> AsyncGenerator[str, None]:
    """Create unique event topic for testing with automatic cleanup."""
    topic_name = f"test-melody-events-{uuid.uuid4().hex[:8]}"

    try:
        # Create the topic
        await redpanda_client.create_topic(topic_name)
        yield topic_name
    finally:
        # Cleanup: delete the topic
        try:
            await redpanda_client.delete_topic(topic_name)
        except RedpandaClientError as e:
            logger.warning("Failed to cleanup event topic %s: %s", topic_name, e)


@pytest_asyncio.fixture
async def command_topic(redpanda_client: RedpandaClient) -> AsyncGenerator[str, None]:
    """Create unique command topic for testing with automatic cleanup."""
    topic_name = f"test-audio-commands-{uuid.uuid4().hex[:8]}"

    try:
        # Create the topic
        await redpanda_client.create_topic(topic_name)
        yield topic_name
    finally:
        # Cleanup: delete the topic
        try:
            await redpanda_client.delete_topic(topic_name)
        except RedpandaClientError as e:
            logger.warning("Failed to cleanup command topic %s: %s", topic_name, e)


@pytest_asyncio.fixture
async def minio_client() -> AsyncGenerator[MinioClient, None]:
    """Real MinIO client on the test server (MINIO_* from service_env)."""
    client = MinioClient()

    yield client


@pytest_asyncio.fixture
async def redpanda_client() -> AsyncGenerator[RedpandaClient, None]:
    """Real Redpanda client for testing."""

    client = create_redpanda_client()

    await client.connect()
    try:
        yield client
    finally:
        # Ensure disconnection
        try:
            if await client.is_connected():
                await client.disconnect()
        except RedpandaClientError as e:
            logger.warning("Failed to disconnect Redpanda client: %s", e)


@pytest.fixture
def temp_mp3_file() -> Generator[Path, None, None]:
    """Create a temporary MP3 file for testing."""
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_file:
        temp_path = Path(temp_file.name)
        # Write some dummy MP3 content
        temp_path.write_bytes(b"dummy mp3 content")

    yield temp_path

    # Cleanup
    if temp_path.exists():
        temp_path.unlink()


@pytest_asyncio.fixture
async def melody_extractor(minio_client: MinioClient, melody_bucket: str) -> MelodyExtractor:
    """Real MelodyExtractor for testing."""
    return MelodyExtractor(
        melody_bucket=melody_bucket,
        minio_client=minio_client,
    )


@pytest_asyncio.fixture
async def command_consumer(redpanda_client: RedpandaClient, command_topic: str) -> NotesCommandConsumer:
    """Real NotesCommandConsumer for testing."""
    return NotesCommandConsumer(
        client=redpanda_client,
        topic=command_topic,
        group_id="test-group",
    )


@pytest_asyncio.fixture
async def event_producer(redpanda_client: RedpandaClient, event_topic: str) -> NotesEventProducer:
    """Real NotesEventProducer for testing."""
    return NotesEventProducer(
        client=redpanda_client,
        topic=event_topic,
    )


@pytest_asyncio.fixture
async def command_handler(
    command_consumer: NotesCommandConsumer,
    event_producer: NotesEventProducer,
    melody_bucket: str,
    vocal_bucket: str,
    event_topic: str,
    command_topic: str,
) -> NotesCommandHandler:
    """Real NotesCommandHandler for testing."""
    return NotesCommandHandler(
        producer=event_producer,
        consumer=command_consumer,
        melody_bucket=melody_bucket,
        vocal_bucket=vocal_bucket,
        event_topic=event_topic,
        command_topic=command_topic,
        max_concurrent=2,
    )


# Environment variable fixtures for configuration testing
@pytest.fixture
def env_melody_bucket() -> str:
    """Environment variable for melody bucket."""
    return "env-melody-bucket"


@pytest.fixture
def env_vocal_bucket() -> str:
    """Environment variable for vocal bucket."""
    return "env-vocal-bucket"


@pytest.fixture
def env_event_topic() -> str:
    """Environment variable for event topic."""
    return "env-melody-events"


@pytest.fixture
def env_command_topic() -> str:
    """Environment variable for command topic."""
    return "env-audio-commands"


@pytest.fixture
def env_max_concurrent() -> str:
    """Environment variable for max concurrent operations."""
    return "5"


# Combined environment fixture
@pytest.fixture
def notes_env_vars(
    env_melody_bucket: str,
    env_vocal_bucket: str,
    env_event_topic: str,
    env_command_topic: str,
    env_max_concurrent: str,
) -> dict[str, str]:
    """All Notes environment variables."""
    return {
        "MELODY_BUCKET": env_melody_bucket,
        "VOCAL_BUCKET": env_vocal_bucket,
        "MELODY_EVENT_TOPIC": env_event_topic,
        "AUDIO_COMMAND_TOPIC": env_command_topic,
        "MAX_CONCURRENT_MELODY_EXTRACTIONS": env_max_concurrent,
    }


# Async test utilities
@pytest.fixture
def event_loop() -> Generator[asyncio.AbstractEventLoop, None, None]:
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


# Test cleanup fixture
@pytest_asyncio.fixture(autouse=True)
async def cleanup_after_test() -> AsyncGenerator[None, None]:
    """Cleanup after each test."""
    yield
    # Add any cleanup logic here if needed
    # For example, cleaning up test files, closing connections, etc.


# Main app fixtures for integration testing
@pytest.fixture
def notes_app() -> FastAPI:
    """Real Notes FastAPI app for testing."""
    return app


@pytest.fixture
def notes_endpoints() -> NotesEndpoints:
    """Notes endpoints instance for testing."""
    return NotesEndpoints(service_name="test-service")


@pytest_asyncio.fixture
async def test_app_with_lifespan() -> FastAPI:
    """Test app with lifespan management."""
    return FastAPI(lifespan=lifespan)


@pytest.fixture(scope="session")
def open_strings_wav(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthesised six-note test clip (shared/utils/synth_clip.py), rendered once per session."""
    from shared.utils.synth_clip import write_wav

    return write_wav(tmp_path_factory.mktemp("clip") / "guitar-open-strings.wav")


@pytest.fixture(scope="session")
def open_strings_midi(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The reference MIDI file for the clip above."""
    from shared.utils.synth_clip import write_reference_midi

    return write_reference_midi(tmp_path_factory.mktemp("ref") / "guitar-open-strings.mid")


@pytest.fixture
def send_command(redpanda_client: RedpandaClient) -> Callable[[str, AudioProcessingCommand], Awaitable[None]]:
    """Put a command on a topic of the real Redpanda, as the karaoke app does."""

    async def send(topic: str, command: AudioProcessingCommand) -> None:
        await redpanda_client.send_message(topic, command.model_dump_json(), command.song_id)

    return send


class ReadEvents(Protocol):
    async def __call__(
        self, topic: str, done: Callable[[list[MelodyEvent]], bool], timeout_s: float = 30.0
    ) -> list[MelodyEvent]: ...


@pytest_asyncio.fixture
async def read_events() -> AsyncGenerator[ReadEvents, None]:
    """Read the melody events on a topic of the real Redpanda until ``done`` says there are enough (or time runs out)."""
    readers: list[RedpandaClient] = []

    async def read(topic: str, done: Callable[[list[MelodyEvent]], bool], timeout_s: float = 30.0) -> list[MelodyEvent]:
        reader = RedpandaClient(group_id=f"test-reader-{uuid.uuid4().hex[:8]}")
        readers.append(reader)
        await reader.connect()
        await reader.subscribe([topic])
        events: list[MelodyEvent] = []
        deadline = time.monotonic() + timeout_s
        while not done(events) and time.monotonic() < deadline:
            for message in await reader.poll_messages(timeout_ms=500):
                payload = message_payload(message)
                if payload is not None:
                    events.append(MelodyEvent.model_validate(payload))
        return events

    yield read
    for reader in readers:
        await reader.disconnect()


async def cancel(task: "asyncio.Task[None]") -> None:
    """Stop a background task a test started and wait for it to end."""
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def object_names(minio_client: MinioClient, bucket: str) -> list[str]:
    """The sorted names of the objects in a bucket."""
    return sorted(str(name) for name in await minio_client.list_objects(bucket))
