"""
Pytest configuration and shared fixtures for BasicPitch service tests.

This file contains all shared fixtures and configuration used across
BasicPitch service test files, following pytest best practices.
"""

import asyncio
import tempfile
import uuid
from collections.abc import AsyncGenerator, Generator
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from fastapi import FastAPI

from basicpitch_command_consumer import BasicPitchCommandConsumer
from basicpitch_command_handler import BasicPitchCommandHandler
from basicpitch_event_producer import BasicPitchEventProducer
from basicpitch_melody_extractor import BasicPitchMelodyExtractor
from main import BasicPitchEndpoints, app, lifespan
from shared.utils.logger import logger
from shared.utils.minio import MinioClient
from shared.utils.redpanda import RedpandaClient, create_redpanda_client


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
        except Exception as e:
            logger.warning(f"Failed to cleanup melody bucket {bucket_name}: {e}")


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
        except Exception as e:
            logger.warning(f"Failed to cleanup vocal bucket {bucket_name}: {e}")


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
        except Exception as e:
            logger.warning(f"Failed to cleanup event topic {topic_name}: {e}")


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
        except Exception as e:
            logger.warning(f"Failed to cleanup command topic {topic_name}: {e}")


@pytest_asyncio.fixture
async def minio_client() -> AsyncGenerator[MinioClient, None]:
    """Real MinIO client for testing with teardown."""
    # Use environment variables or defaults for MinIO connection
    import os

    minio_endpoint = os.getenv("MINIO_ENDPOINT", "localhost:9000")
    minio_access_key = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
    minio_secret_key = os.getenv("MINIO_SECRET_KEY", "minioadmin")
    minio_secure = os.getenv("MINIO_SECURE", "false").lower() == "true"

    client = MinioClient(
        endpoint=minio_endpoint,
        access_key=minio_access_key,
        secret_key=minio_secret_key,
        secure=minio_secure,
    )

    yield client

    # Teardown: ensure client is properly closed
    # Note: MinIO client doesn't have explicit close method, but we ensure cleanup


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
        except Exception as e:
            logger.warning(f"Failed to disconnect Redpanda client: {e}")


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
async def basicpitch_extractor(minio_client: MinioClient, melody_bucket: str) -> BasicPitchMelodyExtractor:
    """Real BasicPitchMelodyExtractor for testing."""
    return BasicPitchMelodyExtractor(
        melody_bucket=melody_bucket,
        minio_client=minio_client,
    )


@pytest_asyncio.fixture
async def command_consumer(redpanda_client: RedpandaClient, command_topic: str) -> BasicPitchCommandConsumer:
    """Real BasicPitchCommandConsumer for testing."""
    return BasicPitchCommandConsumer(
        client=redpanda_client,
        topic=command_topic,
        group_id="test-group",
    )


@pytest_asyncio.fixture
async def event_producer(redpanda_client: RedpandaClient, event_topic: str) -> BasicPitchEventProducer:
    """Real BasicPitchEventProducer for testing."""
    return BasicPitchEventProducer(
        client=redpanda_client,
        topic=event_topic,
    )


@pytest_asyncio.fixture
async def command_handler(
    command_consumer: BasicPitchCommandConsumer,
    event_producer: BasicPitchEventProducer,
    melody_bucket: str,
    vocal_bucket: str,
    event_topic: str,
    command_topic: str,
) -> BasicPitchCommandHandler:
    """Real BasicPitchCommandHandler for testing."""
    return BasicPitchCommandHandler(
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
def basicpitch_env_vars(
    env_melody_bucket: str,
    env_vocal_bucket: str,
    env_event_topic: str,
    env_command_topic: str,
    env_max_concurrent: str,
) -> dict[str, str]:
    """All BasicPitch environment variables."""
    return {
        "MELODY_BUCKET": env_melody_bucket,
        "VOCAL_BUCKET": env_vocal_bucket,
        "MELODY_EVENT_TOPIC": env_event_topic,
        "AUDIO_COMMAND_TOPIC": env_command_topic,
        "MAX_CONCURRENT_MELODY_EXTRACTIONS": env_max_concurrent,
    }


# Test data fixtures
@pytest.fixture
def sample_audio_command() -> dict[str, Any]:
    """Sample audio processing command data."""
    return {
        "song_id": "test-song-123",
        "user_id": "test-user",
        "command": "extract_melody",
        "params": {"audio_path": "minio://vocals/test-song-123_vocals.mp3"},
        "request_id": "test-request-123",
        "version": "1.0",
    }


@pytest.fixture
def sample_melody_event() -> dict[str, Any]:
    """Sample melody event data."""
    return {
        "song_id": "test-song-123",
        "user_id": "test-user",
        "status": "complete",
        "request_id": "test-request-123",
        "midi_minio_key": "test-song-123.mid",
        "mp3_minio_key": "test-song-123.mp3",
        "error": None,
        "timestamp": "1640995200.0",
        "version": "1.0",
    }


@pytest.fixture
def sample_message() -> dict[str, dict[str, dict[str, Any]]]:
    """Sample Kafka message structure."""
    return {
        "value": {
            "content": {
                "song_id": "test-song-123",
                "user_id": "test-user",
                "command": "extract_melody",
                "params": {"audio_path": "minio://vocals/test-song-123_vocals.mp3"},
                "request_id": "test-request-123",
                "version": "1.0",
            }
        }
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
def basicpitch_app() -> FastAPI:
    """Real BasicPitch FastAPI app for testing."""
    return app


@pytest.fixture
def basicpitch_endpoints() -> BasicPitchEndpoints:
    """BasicPitch endpoints instance for testing."""
    return BasicPitchEndpoints(service_name="test-service")


@pytest_asyncio.fixture
async def test_app_with_lifespan() -> FastAPI:
    """Test app with lifespan management."""
    return FastAPI(lifespan=lifespan)


@pytest.fixture
def sample_health_response() -> dict[str, Any]:
    """Sample health response data."""
    return {
        "status": "ok",
        "timestamp": "2025-01-01T00:00:00Z",
        "version": "1.0.0",
        "service_status": "ok",
        "service_message": "BasicPitch service is running",
    }


@pytest.fixture
def sample_error_health_response() -> dict[str, Any]:
    """Sample error health response data."""
    return {
        "status": "ok",
        "timestamp": "2025-01-01T00:00:00Z",
        "version": "1.0.0",
        "service_status": "error",
        "service_message": "Service not initialized",
    }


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
